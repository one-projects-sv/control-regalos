import streamlit as st
import pandas as pd
from datetime import datetime
from supabase import create_client
from fpdf import FPDF
import io

# --- Configuración de página ---
st.set_page_config(page_title="Control de Entrega de Regalos", layout="wide")

# --- Conexión a Supabase ---
@st.cache_resource
def init_supabase():
    url = st.secrets["SUPABASE_URL"]
    key = st.secrets["SUPABASE_KEY"]
    return create_client(url, key)

supabase = init_supabase()

# --- Funciones auxiliares ---
def obtener_empleados():
    """Devuelve todos los empleados de la tabla listado."""
    resp = supabase.table("listado").select("*").order("compania").order("nombre").execute()
    return pd.DataFrame(resp.data)

def obtener_entregas():
    """Devuelve todas las entregas registradas."""
    resp = supabase.table("entregas").select("*").execute()
    return pd.DataFrame(resp.data)

def buscar_empleados(termino):
    """Busca empleados por código o nombre/apellido (case-insensitive)."""
    if not termino:
        return pd.DataFrame()
    # Búsqueda por código exacto o coincidencia parcial en nombre
    resp = supabase.table("listado").select("*").or_(
        f"codigo.eq.{termino},nombre.ilike.%{termino}%"
    ).execute()
    return pd.DataFrame(resp.data)

def registrar_entrega(codigo, tipo_regalo):
    """Inserta una nueva entrega en la tabla."""
    try:
        supabase.table("entregas").insert({
            "codigo_empleado": codigo,
            "tipo_regalo": tipo_regalo
        }).execute()
        return True, None
    except Exception as e:
        return False, str(e)

def calcular_estado_entregas(df_empleados, df_entregas):
    """Añade columnas de estado de entrega a cada empleado."""
    # Pivot: una fila por empleado, columnas pavo y gift_card
    pivot = df_entregas.pivot_table(
        index="codigo_empleado",
        columns="tipo_regalo",
        values="id",
        aggfunc="count"
    ).fillna(0).astype(int).reset_index()
    pivot.columns.name = None
    pivot.rename(columns={"pavo": "tiene_pavo", "gift_card": "tiene_gift_card"}, inplace=True)

    df = df_empleados.merge(pivot, left_on="codigo", right_on="codigo_empleado", how="left")
    df[["tiene_pavo", "tiene_gift_card"]] = df[["tiene_pavo", "tiene_gift_card"]].fillna(0).astype(int)

    # Estado general
    df["completo"] = (df["tiene_pavo"] == 1) & (df["tiene_gift_card"] == 1)
    df["incompleto"] = ((df["tiene_pavo"] == 1) ^ (df["tiene_gift_card"] == 1))
    return df

def generar_pdf(df, titulo="Reporte de Entregas"):
    """Genera un PDF simple con el listado de empleados y sus regalos."""
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Arial", "B", 16)
    pdf.cell(0, 10, titulo, ln=True, align="C")
    pdf.ln(5)

    # Encabezados
    pdf.set_font("Arial", "B", 10)
    pdf.cell(30, 8, "Código", border=1)
    pdf.cell(70, 8, "Nombre", border=1)
    pdf.cell(50, 8, "Compañía", border=1)
    pdf.cell(30, 8, "Pavo", border=1)
    pdf.cell(30, 8, "Gift Card", border=1)
    pdf.ln()

    pdf.set_font("Arial", "", 9)
    for _, row in df.iterrows():
        pdf.cell(30, 7, str(row["codigo"]), border=1)
        pdf.cell(70, 7, str(row["nombre"])[:40], border=1)
        pdf.cell(50, 7, str(row["compania"])[:30], border=1)
        pdf.cell(30, 7, "✓" if row.get("tiene_pavo", 0) == 1 else "✗", border=1)
        pdf.cell(30, 7, "✓" if row.get("tiene_gift_card", 0) == 1 else "✗", border=1)
        pdf.ln()

    return pdf.output(dest="S").encode("latin-1")

# --- Interfaz principal ---
st.title("🎁 Control de Entrega de Regalos")
st.markdown("---")

# --- Sidebar: Navegación ---
menu = st.sidebar.radio("Selecciona una sección:", ["📝 Registrar Entrega", "📊 Dashboard", "📄 Reportes"])

# ============================================================
# SECCIÓN 1: REGISTRAR ENTREGA
# ============================================================
if menu == "📝 Registrar Entrega":
    st.header("Registrar Entrega de Regalo")

    # Búsqueda
    termino = st.text_input("Buscar por código o nombre/apellido:", placeholder="Ej: 12345 o Juan Pérez")

    if termino:
        df_resultados = buscar_empleados(termino)
        if df_resultados.empty:
            st.warning("No se encontraron empleados con ese criterio.")
        else:
            # Obtener entregas existentes para estos empleados
            df_entregas = obtener_entregas()
            df_resultados = calcular_estado_entregas(df_resultados, df_entregas)

            st.subheader("Selecciona el empleado:")
            opciones = df_resultados.apply(
                lambda r: f"{r['codigo']} - {r['nombre']} ({r['compania']})", axis=1
            ).tolist()
            seleccion = st.selectbox("Empleados encontrados:", opciones)

            if seleccion:
                # Extraer código del empleado seleccionado
                codigo_sel = int(seleccion.split(" - ")[0])
                empleado = df_resultados[df_resultados["codigo"] == codigo_sel].iloc[0]

                st.markdown(f"**Empleado:** {empleado['nombre']}  \n"
                            f"**Compañía:** {empleado['compania']}  \n"
                            f"**Área:** {empleado.get('area', 'N/A')}")

                # Estado de regalos
                tiene_pavo = empleado["tiene_pavo"] == 1
                tiene_gc = empleado["tiene_gift_card"] == 1

                if tiene_pavo and tiene_gc:
                    st.error("⚠️ **Este empleado ya recibió ambos regalos (Pavo y Gift Card).** No se puede registrar nuevamente.")
                else:
                    st.subheader("Regalos a entregar:")
                    col1, col2 = st.columns(2)

                    with col1:
                        pavo_disabled = tiene_pavo
                        pavo_check = st.checkbox(
                            "🍗 Pavo",
                            value=False,
                            disabled=pavo_disabled,
                            key="pavo_check"
                        )
                        if pavo_disabled:
                            st.caption("✅ Ya entregado")

                    with col2:
                        gc_disabled = tiene_gc
                        gc_check = st.checkbox(
                            "💳 Gift Card",
                            value=False,
                            disabled=gc_disabled,
                            key="gc_check"
                        )
                        if gc_disabled:
                            st.caption("✅ Ya entregado")

                    if st.button("✅ Registrar Entrega", type="primary"):
                        if not pavo_check and not gc_check:
                            st.warning("Selecciona al menos un regalo para registrar.")
                        else:
                            exitos = []
                            errores = []
                            if pavo_check and not pavo_disabled:
                                ok, err = registrar_entrega(codigo_sel, "pavo")
                                if ok: exitos.append("Pavo")
                                else: errores.append(f"Pavo: {err}")
                            if gc_check and not gc_disabled:
                                ok, err = registrar_entrega(codigo_sel, "gift_card")
                                if ok: exitos.append("Gift Card")
                                else: errores.append(f"Gift Card: {err}")

                            if exitos:
                                st.success(f"✅ Registrado(s): {', '.join(exitos)}")
                                st.rerun()
                            if errores:
                                for e in errores:
                                    st.error(e)

# ============================================================
# SECCIÓN 2: DASHBOARD
# ============================================================
elif menu == "📊 Dashboard":
    st.header("Dashboard de Control")

    df_empleados = obtener_empleados()
    df_entregas = obtener_entregas()
    df = calcular_estado_entregas(df_empleados, df_entregas)

    total = len(df)
    completos = df["completo"].sum()
    con_pavo = (df["tiene_pavo"] == 1).sum()
    con_gc = (df["tiene_gift_card"] == 1).sum()

    # --- Resumen general ---
    st.subheader("Resumen General")
    col1, col2, col3 = st.columns(3)
    col1.metric("Total Empleados", total)
    col2.metric("Entregados Completados", f"{completos} ({completos/total*100:.1f}%)")
    col3.metric("Pendientes", total - completos)

    st.progress(completos / total if total > 0 else 0)
    st.caption(f"Progreso: {completos} de {total} empleados con ambos regalos")

    st.markdown("---")

    # --- Detalle por regalo ---
    st.subheader("Detalle por Regalo")
    col1, col2 = st.columns(2)
    with col1:
        st.metric("🍗 Pavo", f"{con_pavo} de {total} ({con_pavo/total*100:.1f}%)")
        st.progress(con_pavo / total if total > 0 else 0)
    with col2:
        st.metric("💳 Gift Card", f"{con_gc} de {total} ({con_gc/total*100:.1f}%)")
        st.progress(con_gc / total if total > 0 else 0)

    st.markdown("---")

    # --- Apertura por compañía ---
    st.subheader("Apertura por Compañía")
    if "compania" in df.columns:
        por_compania = df.groupby("compania").agg(
            total=("codigo", "count"),
            completos=("completo", "sum"),
            con_pavo=("tiene_pavo", "sum"),
            con_gc=("tiene_gift_card", "sum")
        ).reset_index()

        por_compania["% Completos"] = (por_compania["completos"] / por_compania["total"] * 100).round(1)
        por_compania["% Pavo"] = (por_compania["con_pavo"] / por_compania["total"] * 100).round(1)
        por_compania["% Gift Card"] = (por_compania["con_gc"] / por_compania["total"] * 100).round(1)

        st.dataframe(
            por_compania,
            column_config={
                "total": "Total",
                "completos": "Completados",
                "% Completos": st.column_config.ProgressColumn(format="%.1f%%", min_value=0, max_value=100),
                "% Pavo": st.column_config.ProgressColumn(format="%.1f%%", min_value=0, max_value=100),
                "% Gift Card": st.column_config.ProgressColumn(format="%.1f%%", min_value=0, max_value=100),
            },
            hide_index=True,
            use_container_width=True
        )
    else:
        st.info("La columna 'compania' no está disponible en los datos.")

# ============================================================
# SECCIÓN 3: REPORTES
# ============================================================
elif menu == "📄 Reportes":
    st.header("Reportes Descargables")

    df_empleados = obtener_empleados()
    df_entregas = obtener_entregas()
    df = calcular_estado_entregas(df_empleados, df_entregas)

    # Ordenar: por compañía, luego completos primero, luego incompletos
    df["orden_grupo"] = df["completo"].apply(lambda x: 0 if x else 1)
    df = df.sort_values(["compania", "orden_grupo", "nombre"])

    # --- Vista previa ---
    st.subheader("Vista Previa del Reporte")
    columnas_mostrar = ["codigo", "nombre", "compania", "area", "tiene_pavo", "tiene_gift_card", "completo"]
    df_mostrar = df[columnas_mostrar].copy()
    df_mostrar["tiene_pavo"] = df_mostrar["tiene_pavo"].apply(lambda x: "✅" if x == 1 else "❌")
    df_mostrar["tiene_gift_card"] = df_mostrar["tiene_gift_card"].apply(lambda x: "✅" if x == 1 else "❌")
    df_mostrar["completo"] = df_mostrar["completo"].apply(lambda x: "Completado" if x else "Incompleto")

    st.dataframe(df_mostrar, hide_index=True, use_container_width=True)

    st.markdown("---")

    # --- Descarga CSV ---
    csv = df[columnas_mostrar].to_csv(index=False).encode("utf-8")
    st.download_button(
        label="📥 Descargar CSV",
        data=csv,
        file_name=f"reporte_entregas_{datetime.now().strftime('%Y%m%d_%H%M')}.csv",
        mime="text/csv"
    )

    # --- Descarga PDF ---
    if st.button("📄 Generar PDF"):
        pdf_bytes = generar_pdf(df, "Reporte de Entregas de Regalos")
        st.download_button(
            label="📥 Descargar PDF",
            data=pdf_bytes,
            file_name=f"reporte_entregas_{datetime.now().strftime('%Y%m%d_%H%M')}.pdf",
            mime="application/pdf"
        )
