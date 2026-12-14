import streamlit as st
import pandas as pd
from datetime import datetime
from supabase import create_client
from fpdf import FPDF

st.set_page_config(page_title="Control de Entrega de Regalos", layout="wide")

# ============================================================
# CLIENTE SUPABASE POR SESIÓN
# ============================================================
def get_supabase():
    """
    Crea un cliente Supabase aislado por sesión de navegador.
    Importante: NO usar @st.cache_resource aquí, porque en Streamlit
    todos los usuarios comparten los recursos cacheados y se filtraría
    la sesión de autenticación entre usuarios.
    """
    if "supabase_client" not in st.session_state:
        st.session_state.supabase_client = create_client(
            st.secrets["SUPABASE_URL"],
            st.secrets["SUPABASE_KEY"]
        )
    return st.session_state.supabase_client

# ============================================================
# LOGIN / LOGOUT
# ============================================================
def login_screen():
    st.title("🔐 Iniciar Sesión")
    st.caption("Control de Entrega de Regalos · Fiesta")

    with st.form("login_form", clear_on_submit=False):
        username = st.text_input("Usuario", placeholder="ej: juan.perez")
        password = st.text_input("Contraseña", type="password")
        submit = st.form_submit_button("Ingresar", type="primary", use_container_width=True)

    if submit:
        user_clean = username.strip().lower()
        if not user_clean or not password:
            st.error("Debes ingresar usuario y contraseña.")
            return

        # Internamente se agrega el dominio @fiesta.com
        email = f"{user_clean}@fiesta.com"

        try:
            sb = get_supabase()
            resp = sb.auth.sign_in_with_password({
                "email": email,
                "password": password,
            })
            st.session_state.user = resp.user
            st.rerun()
        except Exception:
            # No mostramos el error técnico por seguridad
            st.error("❌ Credenciales incorrectas. Verifica tu usuario y contraseña.")

def logout():
    try:
        get_supabase().auth.sign_out()
    except Exception:
        pass
    st.session_state.pop("user", None)
    st.session_state.pop("supabase_client", None)
    st.rerun()

# ============================================================
# GATE DE AUTENTICACIÓN
# ============================================================
if "user" not in st.session_state or st.session_state.user is None:
    login_screen()
    st.stop()

# Usuario autenticado
usuario_email = st.session_state.user.email
usuario_nombre = usuario_email.split("@")[0]

# ============================================================
# FUNCIONES DE DATOS
# ============================================================
def obtener_empleados():
    resp = get_supabase().table("listado").select("*").order("compania").order("nombre").execute()
    return pd.DataFrame(resp.data)

def obtener_entregas():
    resp = get_supabase().table("entregas").select("*").execute()
    return pd.DataFrame(resp.data)

def buscar_empleados(termino):
    if not termino:
        return pd.DataFrame()
    # Si el término es numérico, buscar por código exacto; también buscar por nombre
    filtro = f"nombre.ilike.%{termino}%"
    if termino.strip().isdigit():
        filtro = f"codigo.eq.{termino.strip()}," + filtro
    resp = get_supabase().table("listado").select("*").or_(filtro).execute()
    return pd.DataFrame(resp.data)

def registrar_entrega(codigo, tipo_regalo):
    try:
        get_supabase().table("entregas").insert({
            "codigo_empleado": codigo,
            "tipo_regalo": tipo_regalo,
            "entregado_por": st.session_state.user.email,
        }).execute()
        return True, None
    except Exception as e:
        return False, str(e)

def calcular_estado_entregas(df_empleados, df_entregas):
    if df_entregas.empty:
        df = df_empleados.copy()
        df["tiene_pavo"] = 0
        df["tiene_gift_card"] = 0
    else:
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
        df.drop(columns=["codigo_empleado"], inplace=True, errors="ignore")

    df["completo"] = (df["tiene_pavo"] == 1) & (df["tiene_gift_card"] == 1)
    df["incompleto"] = ((df["tiene_pavo"] == 1) ^ (df["tiene_gift_card"] == 1))
    return df

def generar_pdf(df, titulo="Reporte de Entregas"):
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Arial", "B", 16)
    pdf.cell(0, 10, titulo, ln=True, align="C")
    pdf.ln(2)

    pdf.set_font("Arial", "I", 9)
    pdf.cell(0, 6, f"Generado: {datetime.now().strftime('%Y-%m-%d %H:%M')} por {usuario_email}", ln=True, align="C")
    pdf.ln(4)

    # Agrupar por compañía
    for compania, grupo in df.groupby("compania", sort=True):
        # Encabezado de compañía
        pdf.set_font("Arial", "B", 12)
        pdf.set_fill_color(220, 230, 245)
        pdf.cell(0, 8, f"  Compañía: {compania}", ln=True, fill=True)

        # Cabeceras de columnas
        pdf.set_font("Arial", "B", 9)
        pdf.cell(20, 7, "Código", border=1)
        pdf.cell(70, 7, "Nombre", border=1)
        pdf.cell(30, 7, "Pavo", border=1)
        pdf.cell(30, 7, "Gift Card", border=1)
        pdf.cell(35, 7, "Estado", border=1)
        pdf.ln()

        # Subgrupo 1: Completados
        completados = grupo[grupo["completo"] == True]
        if not completados.empty:
            pdf.set_font("Arial", "B", 9)
            pdf.set_fill_color(200, 240, 200)
            pdf.cell(0, 6, "  ✓ Completados (Pavo + Gift Card)", ln=True, fill=True)
            pdf.set_font("Arial", "", 9)
            for _, r in completados.iterrows():
                pdf.cell(20, 6, str(r["codigo"]), border=1)
                pdf.cell(70, 6, str(r["nombre"])[:38], border=1)
                pdf.cell(30, 6, "✓", border=1)
                pdf.cell(30, 6, "✓", border=1)
                pdf.cell(35, 6, "Completado", border=1)
                pdf.ln()

        # Subgrupo 2: Incompletos
        incompletos = grupo[grupo["completo"] == False]
        if not incompletos.empty:
            pdf.set_font("Arial", "B", 9)
            pdf.set_fill_color(250, 235, 200)
            pdf.cell(0, 6, "  ⚠ Incompletos", ln=True, fill=True)
            pdf.set_font("Arial", "", 9)
            for _, r in incompletos.iterrows():
                pdf.cell(20, 6, str(r["codigo"]), border=1)
                pdf.cell(70, 6, str(r["nombre"])[:38], border=1)
                pdf.cell(30, 6, "✓" if r["tiene_pavo"] == 1 else "—", border=1)
                pdf.cell(30, 6, "✓" if r["tiene_gift_card"] == 1 else "—", border=1)
                pdf.cell(35, 6, "Incompleto", border=1)
                pdf.ln()

        pdf.ln(2)

    return bytes(pdf.output(dest="S").encode("latin-1"))

# ============================================================
# SIDEBAR
# ============================================================
with st.sidebar:
    st.markdown("### 🎁 Control de Regalos")
    st.markdown(f"👤 **{usuario_nombre}**")
    st.caption(usuario_email)
    st.markdown("---")
    menu = st.radio(
        "Navegación:",
        ["📝 Registrar Entrega", "📊 Dashboard", "📄 Reportes"],
        label_visibility="collapsed",
    )
    st.markdown("---")
    if st.button("🚪 Cerrar Sesión", use_container_width=True):
        logout()

st.title("🎁 Control de Entrega de Regalos")
st.markdown("---")

# ============================================================
# SECCIÓN 1: REGISTRAR ENTREGA
# ============================================================
if menu == "📝 Registrar Entrega":
    st.header("Registrar Entrega de Regalo")

    termino = st.text_input(
        "Buscar por código o nombre/apellido:",
        placeholder="Ej: 12345 o Juan Pérez",
    )

    if termino:
        df_resultados = buscar_empleados(termino)
        if df_resultados.empty:
            st.warning("No se encontraron empleados con ese criterio.")
        else:
            df_entregas = obtener_entregas()
            df_resultados = calcular_estado_entregas(df_resultados, df_entregas)

            st.subheader("Selecciona el empleado:")
            opciones = df_resultados.apply(
                lambda r: f"{r['codigo']} - {r['nombre']} ({r['compania']})", axis=1
            ).tolist()
            seleccion = st.selectbox("Empleados encontrados:", opciones)

            if seleccion:
                codigo_sel = int(seleccion.split(" - ")[0])
                empleado = df_resultados[df_resultados["codigo"] == codigo_sel].iloc[0]

                st.markdown(
                    f"**Empleado:** {empleado['nombre']}  \n"
                    f"**Código:** {empleado['codigo']}  \n"
                    f"**Compañía:** {empleado['compania']}  \n"
                    f"**Área:** {empleado.get('area', 'N/A')}"
                )

                tiene_pavo = empleado["tiene_pavo"] == 1
                tiene_gc = empleado["tiene_gift_card"] == 1

                if tiene_pavo and tiene_gc:
                    st.error(
                        "⚠️ **Este empleado ya recibió ambos regalos "
                        "(Pavo y Gift Card).** No se puede registrar nuevamente."
                    )
                else:
                    st.subheader("Regalos a entregar:")
                    col1, col2 = st.columns(2)

                    with col1:
                        pavo_disabled = tiene_pavo
                        pavo_check = st.checkbox(
                            "🍗 Pavo",
                            value=False,
                            disabled=pavo_disabled,
                            key=f"pavo_{codigo_sel}",
                        )
                        if pavo_disabled:
                            st.caption("✅ Ya entregado")

                    with col2:
                        gc_disabled = tiene_gc
                        gc_check = st.checkbox(
                            "💳 Gift Card",
                            value=False,
                            disabled=gc_disabled,
                            key=f"gc_{codigo_sel}",
                        )
                        if gc_disabled:
                            st.caption("✅ Ya entregado")

                    if st.button("✅ Registrar Entrega", type="primary"):
                        if not pavo_check and not gc_check:
                            st.warning("Selecciona al menos un regalo para registrar.")
                        else:
                            exitos, errores = [], []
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
    completos = int(df["completo"].sum())
    con_pavo = int((df["tiene_pavo"] == 1).sum())
    con_gc = int((df["tiene_gift_card"] == 1).sum())

    st.subheader("Resumen General")
    c1, c2, c3 = st.columns(3)
    c1.metric("Total Empleados", total)
    c2.metric("Entregados Completados",
              f"{completos} de {total} ({(completos/total*100):.1f}%)")
    c3.metric("Pendientes", total - completos)
    st.progress(completos / total if total else 0)

    st.markdown("---")
    st.subheader("Detalle por Regalo")
    c1, c2 = st.columns(2)
    with c1:
        st.metric("🍗 Pavo", f"{con_pavo} de {total} ({(con_pavo/total*100):.1f}%)")
        st.progress(con_pavo / total if total else 0)
    with c2:
        st.metric("💳 Gift Card", f"{con_gc} de {total} ({(con_gc/total*100):.1f}%)")
        st.progress(con_gc / total if total else 0)

    st.markdown("---")
    st.subheader("Apertura por Compañía")
    por_compania = df.groupby("compania").agg(
        total=("codigo", "count"),
        completos=("completo", "sum"),
        con_pavo=("tiene_pavo", "sum"),
        con_gc=("tiene_gift_card", "sum"),
    ).reset_index()
    por_compania["% Completos"] = (por_compania["completos"] / por_compania["total"] * 100).round(1)
    por_compania["% Pavo"] = (por_compania["con_pavo"] / por_compania["total"] * 100).round(1)
    por_compania["% Gift Card"] = (por_compania["con_gc"] / por_compania["total"] * 100).round(1)

    st.dataframe(
        por_compania,
        column_config={
            "% Completos": st.column_config.ProgressColumn(format="%.1f%%", min_value=0, max_value=100),
            "% Pavo": st.column_config.ProgressColumn(format="%.1f%%", min_value=0, max_value=100),
            "% Gift Card": st.column_config.ProgressColumn(format="%.1f%%", min_value=0, max_value=100),
        },
        hide_index=True,
        use_container_width=True,
    )

# ============================================================
# SECCIÓN 3: REPORTES
# ============================================================
elif menu == "📄 Reportes":
    st.header("Reportes Descargables")

    df_empleados = obtener_empleados()
    df_entregas = obtener_entregas()
    df = calcular_estado_entregas(df_empleados, df_entregas)

    df["orden_grupo"] = df["completo"].apply(lambda x: 0 if x else 1)
    df = df.sort_values(["compania", "orden_grupo", "nombre"])

    st.subheader("Vista Previa")
    columnas = ["codigo", "nombre", "compania", "area",
                "tiene_pavo", "tiene_gift_card", "completo"]
    df_mostrar = df[columnas].copy()
    df_mostrar["tiene_pavo"] = df_mostrar["tiene_pavo"].apply(lambda x: "✅" if x == 1 else "❌")
    df_mostrar["tiene_gift_card"] = df_mostrar["tiene_gift_card"].apply(lambda x: "✅" if x == 1 else "❌")
    df_mostrar["completo"] = df_mostrar["completo"].apply(lambda x: "Completado" if x else "Incompleto")
    st.dataframe(df_mostrar, hide_index=True, use_container_width=True)

    st.markdown("---")

    csv = df[columnas].to_csv(index=False).encode("utf-8")
    st.download_button(
        "📥 Descargar CSV",
        data=csv,
        file_name=f"reporte_entregas_{datetime.now().strftime('%Y%m%d_%H%M')}.csv",
        mime="text/csv",
        use_container_width=True,
    )

    if st.button("📄 Generar PDF", use_container_width=True):
        pdf_bytes = generar_pdf(df, "Reporte de Entregas de Regalos")
        st.download_button(
            "📥 Descargar PDF",
            data=pdf_bytes,
            file_name=f"reporte_entregas_{datetime.now().strftime('%Y%m%d_%H%M')}.pdf",
            mime="application/pdf",
            use_container_width=True,
        )
