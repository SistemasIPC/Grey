"""
Carga de mociones de una asamblea desde un archivo Excel (.xlsx).

Formato esperado (el del acta de ejemplo):
- Fila 1: número de la asamblea (p. ej. «Asamblea Ordinaria – Acta No. 165») y la fecha
  (p. ej. «Fecha: 13, 14, 15 y 16 de noviembre de 2026», o una fecha de Excel).
- Fila de encabezados (la primera con una columna «Descripción»): N°, Tema / Sección, Descripción de la moción,
  ¿Aprobada?, Votos a favor, Votos en contra, Votos en blanco, Observaciones. Se reconocen por su nombre;
  si no hay encabezados se asume: descripción, aprobada, a favor, en contra, en blanco.
- Filas de sección («I SESIÓN – Viernes 13 de noviembre de 2026»): se registran como sesiones.
- Filas de moción. «Unanimidad» en votos a favor = aprobada por unanimidad. Resultados: «Aprobada»,
  «No aprobada», «Elegido(s)…» (elecciones) o vacío / «No consta en el acta» (sin resultado).

Registro: la asamblea se busca por número en el presbiterio; si no existe se crea cerrada (es un acta histórica).
Cada moción queda como moción principal de su sesión, con su resultado, votos y observaciones.
"""
import datetime
import re

from django.core.exceptions import ValidationError
from django.db import transaction

from . import mociones as reglas_mocion
from . import tipos_asamblea
from .asistencia import normalizar
from .models import Asamblea, Modalidad_asamblea, Mocion, Sesion, Tipo_presenta_mocion

MESES = {"enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7, "agosto": 8,
         "septiembre": 9, "setiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12}
ROMANOS = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10}
PRESENTA_IMPORTADA = ("Importada del acta", "IM")
ESTADO_APROBADA, ESTADO_NO_APROBADA = ("Aprobada", "AP"), ("No aprobada", "NA")
ESTADO_ELECCION = ("Elección", "EL")
TAMANO_MAXIMO_MB = 5

RESULTADOS = {"aprobada": "Aprobada", "no_aprobada": "No aprobada", "eleccion": "Elección", "sin_resultado": "Sin resultado"}


# ---------- Lectura ----------
def _texto(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _numero_asamblea(texto):
    t = normalizar(texto)
    m = re.search(r"(?:acta|asamblea)\s*(?:n[o°º]?\.?\s*)?(\d+)", t) or re.search(r"(\d+)\s*$", t)
    return int(m.group(1)) if m else None


def fechas_de(valor):
    """(primera, última) fecha de un texto como «13, 14 y 16 de noviembre de 2026», «13/11/2026» o una fecha de Excel."""
    if isinstance(valor, datetime.datetime):
        return valor.date(), valor.date()
    if isinstance(valor, datetime.date):
        return valor, valor
    t = normalizar(_texto(valor))
    m = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", t)
    if m:
        d = datetime.date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        return d, d
    m = re.search(r"([\d,\sy]+?)\s*de\s+([a-z]+)\s+(?:de|del)\s+(\d{4})", t)
    if m and m.group(2) in MESES:
        dias = [int(x) for x in re.findall(r"\d{1,2}", m.group(1))]
        try:
            fechas = [datetime.date(int(m.group(3)), MESES[m.group(2)], d) for d in dias]
        except ValueError:
            return None, None
        if fechas:
            return min(fechas), max(fechas)
    return None, None


def _entero(v):
    if v is None or _texto(v) == "":
        return None
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def clasificar_resultado(texto):
    t = normalizar(texto)
    if t.startswith(("no aprob", "rechaz", "no paso", "negad")):
        return "no_aprobada"
    if t.startswith("aprob"):
        return "aprobada"
    if t.startswith(("elegid", "electo")):
        return "eleccion"
    return "sin_resultado"


def _columnas(fila):
    """Índices de columna según los encabezados (None si la fila no es de encabezados)."""
    cols = {}
    for i, v in enumerate(fila):
        t = normalizar(_texto(v))
        if not t:
            continue
        if "descrip" in t:
            cols["descripcion"] = i
        elif "aprob" in t or "resultado" in t:
            cols["resultado"] = i
        elif "favor" in t:
            cols["a_favor"] = i
        elif "contra" in t:
            cols["en_contra"] = i
        elif "blanco" in t:
            cols["en_blanco"] = i
        elif "observ" in t:
            cols["observacion"] = i
        elif "tema" in t or "seccion" in t:
            cols["tema"] = i
        elif t in ("n", "no", "n°", "nº", "#", "numero", "n.°", "n.º", "item"):
            cols["n"] = i
    return cols if "descripcion" in cols else None


def leer(archivo):
    """Lee el Excel y devuelve los datos para la vista previa (sin guardar nada)."""
    nombre = getattr(archivo, "name", "") or ""
    if not nombre.lower().endswith((".xlsx", ".xlsm")):
        raise ValidationError("Cargue un archivo de Excel (.xlsx).")
    if getattr(archivo, "size", 0) > TAMANO_MAXIMO_MB * 1024 * 1024:
        raise ValidationError(f"El archivo supera {TAMANO_MAXIMO_MB} MB.")
    try:
        import openpyxl
        wb = openpyxl.load_workbook(archivo, data_only=True, read_only=True)
    except ImportError:
        raise ValidationError("Falta instalar openpyxl en el servidor (pip install openpyxl).")
    except Exception:
        raise ValidationError("No se pudo leer el archivo: verifique que sea un Excel válido (.xlsx).")
    ws = wb.worksheets[0]
    filas = [list(f) for f in ws.iter_rows(values_only=True)]
    wb.close()
    if not filas:
        raise ValidationError("El archivo está vacío.")

    # Fila 1: número de asamblea y fecha (en cualquiera de sus celdas)
    primera = [c for c in filas[0] if _texto(c) or isinstance(c, (datetime.date, datetime.datetime))]
    titulo_asamblea, numero, fecha_ini, fecha_fin, fecha_texto = "", None, None, None, ""
    for c in primera:
        if numero is None and _numero_asamblea(_texto(c)) is not None and not fechas_de(c)[0]:
            numero, titulo_asamblea = _numero_asamblea(_texto(c)), _texto(c)
        ini, fin = fechas_de(c)
        if ini and not fecha_ini:
            fecha_ini, fecha_fin, fecha_texto = ini, fin, _texto(c)
    if numero is None:
        raise ValidationError("La primera fila debe indicar el número de la asamblea (p. ej. «Acta No. 165»).")
    if not fecha_ini:
        raise ValidationError("La primera fila debe indicar la fecha de la asamblea (p. ej. «13 y 14 de noviembre de 2026»).")
    titulo = re.split(r"[–—-]\s*acta", titulo_asamblea, flags=re.I)[0].strip(" –—-") or f"Asamblea {numero}"

    # Encabezados (o columnas por posición)
    inicio, cols = 1, None
    for i, f in enumerate(filas[1:6], start=1):
        cols = _columnas(f)
        if cols:
            inicio = i + 1
            break
    if not cols:
        cols = {"descripcion": 0, "resultado": 1, "a_favor": 2, "en_contra": 3, "en_blanco": 4}
    col = lambda fila, clave: fila[cols[clave]] if clave in cols and cols[clave] < len(fila) else None

    sesiones, mociones, advertencias, notas = [], [], [], []
    sesion_actual = None
    for n_fila, fila in enumerate(filas[inicio:], start=inicio + 1):
        if not any(_texto(c) for c in fila):
            continue
        descripcion = _texto(col(fila, "descripcion"))
        primera_celda = next((_texto(c) for c in fila if _texto(c)), "")
        if not descripcion:
            t = normalizar(primera_celda)
            if t.startswith("nota"):
                notas.append(primera_celda)
            elif "sesion" in t:
                m = re.match(r"([ivx]+)\s", t)
                ini, _ = fechas_de(primera_celda)
                sesiones.append({"nombre": primera_celda[:200], "numero": ROMANOS.get(m.group(1)) if m else None,
                                 "fecha": ini.isoformat() if ini else None})
                sesion_actual = len(sesiones) - 1
            else:
                advertencias.append(f"Fila {n_fila}: se omitió porque no tiene descripción de moción.")
            continue
        texto_resultado = _texto(col(fila, "resultado"))
        resultado = clasificar_resultado(texto_resultado)
        favor_txt = normalizar(_texto(col(fila, "a_favor")))
        unanimidad = favor_txt.startswith("unanim")
        votos = {k: (None if unanimidad and k == "a_favor" else _entero(col(fila, k))) for k in ("a_favor", "en_contra", "en_blanco")}
        if unanimidad and resultado == "sin_resultado":
            resultado = "aprobada"
        m = {"fila": n_fila, "n": _texto(col(fila, "n")), "tema": _texto(col(fila, "tema")), "descripcion": descripcion,
             "resultado": resultado, "resultado_display": RESULTADOS[resultado], "texto_resultado": texto_resultado,
             "unanimidad": unanimidad, **votos, "observacion": _texto(col(fila, "observacion")), "sesion": sesion_actual}
        if resultado == "sin_resultado":
            advertencias.append(f"Fila {n_fila}: sin resultado ({texto_resultado or 'vacío'}); se registra sin votar.")
        elif resultado == "eleccion":
            advertencias.append(f"Fila {n_fila}: elección; se registra como moción con el resultado «{texto_resultado}».")
        elif (resultado == "aprobada" and votos["a_favor"] is not None and votos["en_contra"] is not None
              and votos["a_favor"] <= votos["en_contra"]):
            advertencias.append(f"Fila {n_fila}: figura aprobada con {votos['a_favor']} a favor y {votos['en_contra']} en contra; verifique.")
        mociones.append(m)
    if not mociones:
        raise ValidationError("No se encontraron mociones en el archivo.")
    return {"archivo": nombre, "numero": numero, "titulo": titulo, "titulo_completo": titulo_asamblea,
            "tipo": "Extraordinaria" if "extraordinari" in normalizar(titulo_asamblea) else "Ordinaria",
            "fecha_texto": fecha_texto,
            "fecha_inicio": fecha_ini.isoformat(), "fecha_fin": fecha_fin.isoformat(),
            "sesiones": sesiones, "mociones": mociones, "advertencias": advertencias, "notas": notas,
            "resumen": {k: sum(1 for x in mociones if x["resultado"] == k) for k in RESULTADOS}}


# ---------- Registro ----------
def asamblea_existente(presbiterio, datos):
    return Asamblea.objects.filter(organizacion=presbiterio, numero=datos["numero"]).order_by("-fecha_inicio").first()


def _modalidad():
    mods = list(Modalidad_asamblea.objects.all())
    return next((m for m in mods if normalizar(m.descripcion) == "presencial"), mods[0] if mods else None) or \
        Modalidad_asamblea.objects.create(codigo="P", descripcion="Presencial")


def _resultado_texto(m):
    if m["resultado"] == "eleccion":
        return m["texto_resultado"]
    if m["resultado"] == "sin_resultado":
        return m["texto_resultado"] or "Sin resultado registrado en el acta."
    estado = "Aprobada" if m["resultado"] == "aprobada" else "No aprobada"
    if m["unanimidad"]:
        return f"{estado} por unanimidad."
    if any(m[k] is not None for k in ("a_favor", "en_contra", "en_blanco")):
        return (f"{estado}: {m['a_favor'] or 0} a favor, {m['en_contra'] or 0} en contra, "
                f"{m['en_blanco'] or 0} en blanco (registro del acta).")
    return f"{estado}."


def registrar(presbiterio, datos, usuario, omitir_repetidas=True):
    """Crea (o completa) la asamblea, sus sesiones y las mociones. Devuelve (asamblea, creadas, omitidas, creada_asamblea)."""
    from .cierre_asamblea import estado_cerrada
    with transaction.atomic():
        asamblea = asamblea_existente(presbiterio, datos)
        creada_asamblea = asamblea is None
        if asamblea and not asamblea.id_tipo_id:   # asamblea anterior al campo «tipo»: se completa con el acta
            asamblea.id_tipo = tipos_asamblea.desde_texto(datos.get("titulo_completo") or datos["titulo"])
            asamblea.save(update_fields=["id_tipo"])
        if creada_asamblea:
            asamblea = Asamblea.objects.create(
                id_usuario=usuario, organizacion=presbiterio, numero=datos["numero"], titulo=datos["titulo"][:200],
                descripcion=f"Cargada desde el archivo «{datos['archivo']}». {datos['fecha_texto']}".strip(),
                fecha_inicio=datetime.date.fromisoformat(datos["fecha_inicio"]),
                fecha_fin=datetime.date.fromisoformat(datos["fecha_fin"]),
                hora_inicio=datetime.time(8), hora_fin=datetime.time(18),
                id_estado=estado_cerrada(), finalizada=True, id_modalidad=_modalidad(),
                id_tipo=tipos_asamblea.desde_texto(datos.get("titulo_completo") or datos["titulo"]))
        # Sesiones: por número romano (I, II…) o por nombre; si no existe, se crea cerrada
        sesiones = []
        for s in datos["sesiones"]:
            obj = None
            if s["numero"]:
                obj = asamblea.sesiones.filter(numero=s["numero"]).first()
            obj = obj or asamblea.sesiones.filter(nombre=s["nombre"]).first()
            if not obj:
                obj = Sesion(asamblea=asamblea, nombre=s["nombre"], estado=Sesion.CERRADA,
                             fecha_programada=datetime.date.fromisoformat(s["fecha"]) if s["fecha"] else None)
                if s["numero"] and not asamblea.sesiones.filter(numero=s["numero"]).exists():
                    obj.numero = s["numero"]
                obj.save()
            sesiones.append(obj)
        tipo = reglas_mocion.tipo_principal()
        presenta = reglas_mocion._catalogo(Tipo_presenta_mocion, PRESENTA_IMPORTADA)
        estados = {"aprobada": reglas_mocion.estado(ESTADO_APROBADA), "no_aprobada": reglas_mocion.estado(ESTADO_NO_APROBADA),
                   "eleccion": reglas_mocion.estado(ESTADO_ELECCION),
                   "sin_resultado": reglas_mocion.estado(reglas_mocion.ESTADO_SIN_TRATAMIENTO)}
        existentes = set(Mocion.objects.filter(id_asamblea=asamblea).values_list("mocion", flat=True)) if omitir_repetidas else set()
        creadas = omitidas = 0
        for m in datos["mociones"]:
            if m["descripcion"] in existentes:
                omitidas += 1
                continue
            obs = [f"N.º {m['n']} en el acta" if m["n"] else "", f"Tema: {m['tema']}" if m["tema"] else "", m["observacion"]]
            titulo = m["descripcion"] if len(m["descripcion"]) <= 200 else m["descripcion"][:197] + "…"
            Mocion.objects.create(
                id_asamblea=asamblea, titulo=titulo, mocion=m["descripcion"], id_tipo=tipo, id_tipo_presenta=presenta,
                id_estado=estados[m["resultado"]], votada=m["resultado"] != "sin_resultado",
                afavor=m["a_favor"], encontra=m["en_contra"], enblanco=m["en_blanco"],
                resultado=_resultado_texto(m), observacion=" · ".join(x for x in obs if x),
                sesion=sesiones[m["sesion"]] if m["sesion"] is not None and m["sesion"] < len(sesiones) else None,
                registrada_por=usuario)
            existentes.add(m["descripcion"])
            creadas += 1
    return asamblea, creadas, omitidas, creada_asamblea
