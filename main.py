"""
Microservicio simulador de facturación electrónica SRI (Ecuador).
Genera XML (estructura simplificada tipo SRI) y PDF (con reportlab) a partir
de los datos de una factura, y devuelve ambos documentos codificados en Base64.
"""

import base64
import io
import os
import random
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import List

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

app = FastAPI(title="Simulador SRI - Generador de Comprobantes")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOGO_PATH = os.path.join(BASE_DIR, "logo.png")

# Datos fijos de la empresa emisora (simulación). En un caso real vendrían
# de configuración / base de datos.
EMPRESA = {
    "razonSocial": "MI EMPRESA ECOMMERCE S.A.",
    "nombreComercial": "MiEcommerce",
    "ruc": "1792345678001",
    "dirMatriz": "Av. Siempre Viva 123, Quito - Ecuador",
    "contribuyenteEspecial": "N/A",
    "obligadoContabilidad": "SI",
}


# --------------------------------------------------------------------------
# Modelos de entrada (Pydantic)
# --------------------------------------------------------------------------
class Cliente(BaseModel):
    nombre: str
    dni_ruc: str = Field(..., alias="dni_ruc")
    correo: str

    class Config:
        populate_by_name = True


class DetalleItem(BaseModel):
    producto: str
    cantidad: float
    precio_unitario: float = Field(..., alias="precio_unitario")
    total: float

    class Config:
        populate_by_name = True


class Totales(BaseModel):
    subtotal: float
    iva: float
    total: float


class ComprobanteRequest(BaseModel):
    cliente: Cliente
    detalles: List[DetalleItem]
    totales: Totales


# --------------------------------------------------------------------------
# Utilidades
# --------------------------------------------------------------------------
def generar_clave_acceso() -> str:
    """Genera una clave de acceso simulada (no sigue el algoritmo real del SRI)."""
    fecha = datetime.now().strftime("%d%m%Y")
    secuencial = "".join(str(random.randint(0, 9)) for _ in range(9))
    return f"{fecha}01{EMPRESA['ruc']}1{secuencial}12345678"


def construir_xml(data: ComprobanteRequest) -> bytes:
    factura = ET.Element("factura", {"id": "comprobante", "version": "1.0.0"})

    # ---- infoTributaria ----
    info_tributaria = ET.SubElement(factura, "infoTributaria")
    ET.SubElement(info_tributaria, "ambiente").text = "1"  # 1=Pruebas, 2=Producción
    ET.SubElement(info_tributaria, "tipoEmision").text = "1"
    ET.SubElement(info_tributaria, "razonSocial").text = EMPRESA["razonSocial"]
    ET.SubElement(info_tributaria, "nombreComercial").text = EMPRESA["nombreComercial"]
    ET.SubElement(info_tributaria, "ruc").text = EMPRESA["ruc"]
    ET.SubElement(info_tributaria, "claveAcceso").text = generar_clave_acceso()
    ET.SubElement(info_tributaria, "codDoc").text = "01"  # 01 = Factura
    ET.SubElement(info_tributaria, "estab").text = "001"
    ET.SubElement(info_tributaria, "ptoEmi").text = "001"
    ET.SubElement(info_tributaria, "secuencial").text = str(
        random.randint(1, 999999999)
    ).zfill(9)
    ET.SubElement(info_tributaria, "dirMatriz").text = EMPRESA["dirMatriz"]

    # ---- infoFactura ----
    info_factura = ET.SubElement(factura, "infoFactura")
    ET.SubElement(info_factura, "fechaEmision").text = datetime.now().strftime(
        "%d/%m/%Y"
    )
    ET.SubElement(info_factura, "dirEstablecimiento").text = EMPRESA["dirMatriz"]
    ET.SubElement(info_factura, "obligadoContabilidad").text = EMPRESA[
        "obligadoContabilidad"
    ]
    ET.SubElement(info_factura, "tipoIdentificacionComprador").text = (
        "04" if len(data.cliente.dni_ruc) == 13 else "05"
    )  # 04=RUC, 05=Cédula
    ET.SubElement(info_factura, "razonSocialComprador").text = data.cliente.nombre
    ET.SubElement(info_factura, "identificacionComprador").text = data.cliente.dni_ruc
    ET.SubElement(info_factura, "totalSinImpuestos").text = f"{data.totales.subtotal:.2f}"
    ET.SubElement(info_factura, "totalDescuento").text = "0.00"

    total_con_impuestos = ET.SubElement(info_factura, "totalConImpuestos")
    total_impuesto = ET.SubElement(total_con_impuestos, "totalImpuesto")
    ET.SubElement(total_impuesto, "codigo").text = "2"  # IVA
    ET.SubElement(total_impuesto, "codigoPorcentaje").text = "2"
    ET.SubElement(total_impuesto, "baseImponible").text = f"{data.totales.subtotal:.2f}"
    ET.SubElement(total_impuesto, "valor").text = f"{data.totales.iva:.2f}"

    ET.SubElement(info_factura, "propina").text = "0.00"
    ET.SubElement(info_factura, "importeTotal").text = f"{data.totales.total:.2f}"
    ET.SubElement(info_factura, "moneda").text = "DOLAR"

    # ---- detalles ----
    detalles_el = ET.SubElement(factura, "detalles")
    for item in data.detalles:
        detalle = ET.SubElement(detalles_el, "detalle")
        ET.SubElement(detalle, "descripcion").text = item.producto
        ET.SubElement(detalle, "cantidad").text = f"{item.cantidad:.2f}"
        ET.SubElement(detalle, "precioUnitario").text = f"{item.precio_unitario:.2f}"
        ET.SubElement(detalle, "descuento").text = "0.00"
        ET.SubElement(detalle, "precioTotalSinImpuesto").text = f"{item.total:.2f}"

    return ET.tostring(factura, encoding="utf-8", xml_declaration=True)


def construir_pdf(data: ComprobanteRequest) -> bytes:
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4

    margin = 20 * mm
    y = height - margin

    # ---- Cabecera: logo a la izquierda, datos de la empresa a la derecha ----
    logo_width, logo_height = 35 * mm, 20 * mm
    if os.path.exists(LOGO_PATH):
        try:
            logo = ImageReader(LOGO_PATH)
            c.drawImage(
                logo,
                margin,
                y - logo_height,
                width=logo_width,
                height=logo_height,
                preserveAspectRatio=True,
                mask="auto",
            )
        except Exception:
            # Si el logo está corrupto o no se puede leer, se omite sin romper el PDF.
            pass

    text_x = width - margin
    c.setFont("Helvetica-Bold", 11)
    c.drawRightString(text_x, y - 5, EMPRESA["razonSocial"])
    c.setFont("Helvetica", 9)
    c.drawRightString(text_x, y - 18, f"RUC: {EMPRESA['ruc']}")
    c.drawRightString(text_x, y - 30, EMPRESA["dirMatriz"])
    c.drawRightString(text_x, y - 42, "FACTURA - Simulación SRI")

    y -= logo_height + 15

    c.setLineWidth(0.5)
    c.line(margin, y, width - margin, y)
    y -= 20

    # ---- Datos del cliente ----
    c.setFont("Helvetica-Bold", 10)
    c.drawString(margin, y, "Datos del Cliente")
    y -= 14
    c.setFont("Helvetica", 9)
    c.drawString(margin, y, f"Nombre: {data.cliente.nombre}")
    y -= 12
    c.drawString(margin, y, f"DNI/RUC: {data.cliente.dni_ruc}")
    y -= 12
    c.drawString(margin, y, f"Correo: {data.cliente.correo}")
    y -= 12
    c.drawString(margin, y, f"Fecha de emisión: {datetime.now().strftime('%d/%m/%Y')}")
    y -= 20

    # ---- Tabla de detalles ----
    col_producto = margin
    col_cantidad = margin + 260
    col_precio = margin + 330
    col_total = margin + 410

    c.setFont("Helvetica-Bold", 9)
    c.setFillColor(colors.whitesmoke)
    c.rect(margin, y - 14, width - 2 * margin, 16, fill=1, stroke=0)
    c.setFillColor(colors.black)
    c.drawString(col_producto, y - 10, "Producto")
    c.drawString(col_cantidad, y - 10, "Cant.")
    c.drawString(col_precio, y - 10, "P. Unit.")
    c.drawString(col_total, y - 10, "Total")
    y -= 24

    c.setFont("Helvetica", 9)
    for item in data.detalles:
        if y < 80:  # salto de página simple si se llena
            c.showPage()
            y = height - margin
        c.drawString(col_producto, y, item.producto[:45])
        c.drawRightString(col_cantidad + 30, y, f"{item.cantidad:.2f}")
        c.drawRightString(col_precio + 40, y, f"{item.precio_unitario:.2f}")
        c.drawRightString(col_total + 40, y, f"{item.total:.2f}")
        y -= 16

    y -= 10
    c.line(margin, y, width - margin, y)
    y -= 20

    # ---- Totales ----
    c.setFont("Helvetica", 10)
    c.drawRightString(col_total + 40, y, f"Subtotal: {data.totales.subtotal:.2f}")
    y -= 14
    c.drawRightString(col_total + 40, y, f"IVA: {data.totales.iva:.2f}")
    y -= 14
    c.setFont("Helvetica-Bold", 11)
    c.drawRightString(col_total + 40, y, f"TOTAL: {data.totales.total:.2f}")

    c.showPage()
    c.save()
    buffer.seek(0)
    return buffer.read()


# --------------------------------------------------------------------------
# Endpoint
# --------------------------------------------------------------------------
@app.post("/generar_comprobante")
def generar_comprobante(data: ComprobanteRequest):
    try:
        xml_bytes = construir_xml(data)
        pdf_bytes = construir_pdf(data)

        return {
            "status": "success",
            "xml_b64": base64.b64encode(xml_bytes).decode("utf-8"),
            "pdf_b64": base64.b64encode(pdf_bytes).decode("utf-8"),
        }
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail=f"Error generando el comprobante: {exc}"
        )


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", 8000))
    uvicorn.run("main:app", host="0.0.0.0", port=port)
