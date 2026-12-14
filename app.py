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
    NO usar @st.cache_resource: en Streamlit todos los usuarios
    comparten recursos cacheados y se filtraría la sesión de auth.
    """
    if "supabase_client" not in st.session_state:
        st.session_state.supabase_client = create_client(
            st.secrets["SUPABASE_URL"],
            st.secrets["SUPABASE_KEY"],
        )
    return st.session_state.supabase_client

# ============================================================
# LOGIN / LOGOUT
# ============================================================
def login_screen():
    st.title("🎁 Control de Regalos")
    st.caption("Inicia sesión para continuar")

    with st.form("login_form", clear_on_submit=False):
        username = st.text_input("Usuario", placeholder="ej: juan.perez")
        password = st.text_input("Contraseña", type="password")
        submit = st.form_submit_button("Ingresar", type="primary", use_container_width=True)

    if submit:
        user_clean = username.strip().lower()
        if not user_clean or not password:
            st.error("Debes ingresar usuario y contraseña.")
            return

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
            st.error("❌ Credenciales incorrectas. Verifica tu usuario y contraseña.")

def logout():
    try:
        get_supabase().auth.sign_out()
    except Exception:
        pass
    st.session_state.pop("user", None)
    st.session_state.pop("supabase_client", None)
    st.session_state.pop("empleado_sel_codigo", None)
    st.session_state.pop("busqueda_termino", None)
    st.session_state.pop("ultimo_termino", None)
    st.session_state.pop("animacion_registro", None)
    st.rerun()

# ============================================================
# GATE DE AUTENTICACIÓN
# ============================================================
if "user" not in st.session_state or st.session_state.user is None:
    login_screen()
    st.stop()

usuario_email = st.session_state.user.email
usuario_nombre = usuario_email.split("@")[0]

# ============================================================
# FUNCIONES DE DATOS
# ============================================================
def obtener_empleados():
    resp = (
        get_supabase()
        .table("listado")
        .select("*")
        .order("compania")
        .order("nombre")
        .execute()
    )
    return pd.DataFrame(resp.data)

def obtener_entregas():
    resp = get_supabase().table("entregas").select("*").execute()
    return pd.DataFrame(resp.data)

def buscar_empleados(termino):
    """
    Busca empleados por código o nombre.
    Consultas separadas (sin or_()) porque el filtro compuesto
    or_() con ilike falla silenciosamente en varias versiones.
    """
    if not termino or not termino.strip():
        return pd.DataFrame()

    termino = termino.strip()
    sb = get_supabase()
    resultados = []
    errores = []

    try:
        resp = sb.table("listado").select("*").ilike("nombre", f"%{termino}%").execute()
        if resp.data:
            resultados.extend(resp.data)
    except Exception as e:
        errores.append(f"Búsqueda por nombre falló: {e}")

    if termino.isdigit():
        try:
            resp2 = sb.table("listado").select("*").eq("codigo", int(termino)).execute()
            if resp2.data:
                resultados.extend(resp2.data)
        except Exception as e:
            errores.append(f"Búsqueda por código falló: {e}")

    for e in errores:
        st.warning(f"⚠️ {e}")

    if not resultados:
        return pd.DataFrame()

    df = pd.DataFrame(resultados).drop_duplicates(subset=["codigo"]).reset_index(drop=True)
    df = df.sort_values("nombre").reset_index(drop=True)
    return df

def diagnostico_busqueda(termino):
    with st.expander("🔍 Ver diagnóstico"):
        try:
            sb = get_supabase()

            session = sb.auth.get_session()
            if session is None:
                st.error("⚠️ Tu sesión expiró. Cierra sesión y vuelve a entrar.")
                return
            st.success(f"✅ Sesión activa: {session.user.email}")

            try:
                resp = sb.table("listado").select("codigo", count="exact").limit(1).execute()
                st.write(f"Registros accesibles en `listado`: **{resp.count}**")
                if resp.count == 0:
                    st.error(
                        "⚠️ La tabla `listado` devuelve 0 filas. "
                        "Falta política SELECT para `authenticated`:\n\n"
                        "```sql\n"
                        "CREATE POLICY \"listado_select_authenticated\"\n"
                        "  ON listado FOR SELECT TO authenticated USING (true);\n"
                        "```"
                    )
                    return
            except Exception as e:
                st.error(f"Error consultando `listado`: {e}")
                return

            try:
                muestra = sb.table("listado").select("codigo,nombre").limit(10).execute()
                if muestra.data:
                    st.write("Primeros 10 registros visibles:")
                    st.dataframe(pd.DataFrame(muestra.data), hide_index=True)
            except Exception as e:
                st.warning(f"No se pudo obtener muestra: {e}")

            st.write(f"Término buscado: `{termino}` (largo: {len(termino)})")
            st.info(
                "Si los registros SÍ son accesibles pero tu término no coincide, "
                "revisa mayúsculas/acentos. Prueba con solo una parte del nombre "
                "o con el código numérico."
            )
        except Exception as e:
            st.error(f"Error de conexión con Supabase: {e}")

def registrar_entrega(codigo, tipo_regalo):
    """Inserta una entrega con errores traducidos a mensajes claros."""
    try:
        get_supabase().table("entregas").insert({
            "codigo_empleado": codigo,
            "tipo_regalo": tipo_regalo,
            "entregado_por": st.session_state.user.email,
        }).execute()
        return True, None
    except Exception as e:
        msg = str(e)

        if "42501" in msg or "row-level security" in msg.lower():
            return False, (
                "RLS bloqueando INSERT en `entregas`. Ejecuta en Supabase:\n\n"
                "```sql\n"
                "CREATE POLICY \"entregas_insert_authenticated\"\n"
                "  ON entregas FOR INSERT TO authenticated WITH CHECK (true);\n"
                "```"
            )

        if "23505" in msg or "duplicate key" in msg.lower():
            return False, "Este regalo ya fue registrado para este empleado (duplicado)."

        if "23503" in msg or "foreign key" in msg.lower():
            return False, "El código de empleado no existe en la tabla `listado`."

        return False, f"Error inesperado: {msg}"

def calcular_estado_entregas(df_empleados, df_entregas):
    """
    Añade columnas tiene_pavo, tiene_gift_card, completo e incompleto.
    Garantiza que ambas columnas existan aunque la tabla entregas
    solo tenga registros de uno de los dos regalos.
    """
    if df_empleados is None or df_empleados.empty:
        return pd.DataFrame(
            columns=[
                "codigo", "nombre", "compania", "area",
                "tiene_pavo", "tiene_gift_card", "completo", "incompleto",
            ]
        )

    df = df_empleados.copy()

    for c in ["tiene_pavo", "tiene_gift_card", "completo", "incompleto", "codigo_empleado"]:
        if c in df.columns:
            df.drop(columns=[c], inplace=True)

    if df_entregas is None or df_entregas.empty:
        df["tiene_pavo"] = 0
        df["tiene_gift_card"] = 0
    else:
        counts = (
            df_entregas.groupby(["codigo_empleado", "tipo_regalo"])
            .size()
            .unstack(fill_value=0)
            .reset_index()
        )
        counts.columns.name = None
        counts = counts.rename(
            columns={"pavo": "tiene_pavo", "gift_card": "tiene_gift_card"}
        )

        if "tiene_pavo" not in counts.columns:
            counts["tiene_pavo"] = 0
        if "tiene_gift_card" not in counts.columns:
            counts["tiene_gift_card"] = 0

        df = df.merge(counts, left_on="codigo", right_on="codigo_empleado", how="left")
        df.drop(columns=["codigo_empleado"], inplace=True, errors="ignore")
        df["tiene_pavo"] = df["tiene_pavo"].fillna(0).astype(int)
        df["tiene_gift_card"] = df["tiene_gift_card"].fillna(0).astype(int)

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

    for compania, grupo in df.groupby("compania", sort=True):
        pdf.set_font("Arial", "B", 12)
        pdf.set_fill_color(220, 230, 245)
        pdf.cell(0, 8, f"  Compañía: {compania}", ln=True, fill=True)

        pdf.set_font("Arial", "B", 9)
        pdf.cell(20, 7, "Código", border=1)
        pdf.cell(70, 7, "Nombre", border=1)
        pdf.cell(30, 7, "Pavo", border=1)
        pdf.cell(30, 7, "Gift Card", border=1)
        pdf.cell(35, 7, "Estado", border=1)
        pdf.ln()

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

    # Animación / confirmación tras un registro exitoso
    if st.session_state.get("animacion_registro"):
        st.balloons()
        st.toast(st.session_state.get("mensaje_registro", "✅ Entrega registrada"), icon="🎉")
        st.success(st.session_state.get("mensaje_registro", "✅ Entrega registrada"))
        st.session_state["animacion_registro"] = False

    termino = st.text_input(
        "Buscar por código o nombre/apellido:",
        placeholder="Ej: 12345 o juan",
        key="busqueda_termino",
    )

    # --- Recuadro de resumen global debajo de la búsqueda ---
    df_todos_emp = obtener_empleados()
    df_todas_ent = obtener_entregas()
    df_global = calcular_estado_entregas(df_todos_emp, df_todas_ent)

    total_global = len(df_global)
    completos_global = int(df_global["completo"].sum()) if total_global else 0
    solo_pavo_global = int(
        ((df_global["tiene_pavo"] == 1) & (df_global["tiene_gift_card"] == 0)).sum()
    ) if total_global else 0
    solo_gc_global = int(
        ((df_global["tiene_pavo"] == 0) & (df_global["tiene_gift_card"] == 1)).sum()
    ) if total_global else 0

    pct_completos = (completos_global / total_global * 100) if total_global else 0.0
    pct_solo_pavo = (solo_pavo_global / total_global * 100) if total_global else 0.0
    pct_solo_gc = (solo_gc_global / total_global * 100) if total_global else 0.0

    with st.container(border=True):
        st.markdown(
            f"**Completos:** {completos_global} de {total_global} ({pct_completos:.1f}%)  \n"
            f"**Solo Pavo:** {solo_pavo_global} de {total_global} ({pct_solo_pavo:.1f}%)  \n"
            f"**Solo Gift Card:** {solo_gc_global} de {total_global} ({pct_solo_gc:.1f}%)"
        )

    # Si cambia el término de búsqueda, limpiar la selección previa
    if termino != st.session_state.get("ultimo_termino", ""):
        st.session_state["ultimo_termino"] = termino
        st.session_state.pop("empleado_sel_codigo", None)

    if termino:
        df_resultados = buscar_empleados(termino)

        if df_resultados.empty:
            st.warning(f"No se encontraron empleados con el criterio: **{termino}**")
            diagnostico_busqueda(termino)
        else:
            df_resultados = calcular_estado_entregas(df_resultados, df_todas_ent)

            st.success(f"Se encontraron **{len(df_resultados)}** coincidencia(s).")

            # ----------------------------------------------------
            # LISTA VISIBLE DE COINCIDENCIAS (no desplegable)
            # ----------------------------------------------------
            st.subheader("Coincidencias encontradas:")
            for _, r in df_resultados.iterrows():
                cod = int(r["codigo"])
                ya_pavo = r["tiene_pavo"] == 1
                ya_gc = r["tiene_gift_card"] == 1

                with st.container(border=True):
                    c1, c2, c3, c4 = st.columns([4, 2, 2, 1.3])
                    with c1:
                        st.markdown(f"**{cod} - {r['nombre']}**")
                        st.caption(f"Área: {r.get('area', 'N/A')}")
                    with c2:
                        st.caption(f"Compañía: **{r['compania']}**")
                    with c3:
                        st.markdown(
                            f"🍗 Pavo: {'✅' if ya_pavo else '❌'}  \n"
                            f"💳 Gift Card: {'✅' if ya_gc else '❌'}"
                        )
                    with c4:
                        if st.button(
                            "Seleccionar",
                            key=f"sel_{cod}",
                            use_container_width=True,
                            type=(
                                "primary"
                                if st.session_state.get("empleado_sel_codigo") == cod
                                else "secondary"
                            ),
                        ):
                            st.session_state["empleado_sel_codigo"] = cod
                            st.rerun()

            # ----------------------------------------------------
            # PANEL DE REGISTRO PARA EL EMPLEADO SELECCIONADO
            # ----------------------------------------------------
            codigo_sel = st.session_state.get("empleado_sel_codigo")
            if codigo_sel is not None and codigo_sel in df_resultados["codigo"].values:
                st.markdown("---")
                empleado = df_resultados[df_resultados["codigo"] == codigo_sel].iloc[0]

                st.subheader("Empleado seleccionado")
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
                                if ok:
                                    exitos.append("Pavo")
                                else:
                                    errores.append(f"Pavo: {err}")
                            if gc_check and not gc_disabled:
                                ok, err = registrar_entrega(codigo_sel, "gift_card")
                                if ok:
                                    exitos.append("Gift Card")
                                else:
                                    errores.append(f"Gift Card: {err}")

                            if exitos:
                                st.session_state["mensaje_registro"] = (
                                    f"✅ Registrado(s): {', '.join(exitos)}"
                                )
                                st.session_state["animacion_registro"] = True
                                st.session_state["busqueda_termino"] = ""
                                st.session_state.pop("ultimo_termino", None)
                                st.session_state.pop("empleado_sel_codigo", None)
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
    completos = int(df["completo"].sum()) if total else 0
    con_pavo = int((df["tiene_pavo"] == 1).sum()) if total else 0
    con_gc = int((df["tiene_gift_card"] == 1).sum()) if total else 0

    st.subheader("Resumen General")
    c1, c2, c3 = st.columns(3)
    c1.metric("Total Empleados", total)
    c2.metric(
        "Entregados Completados",
        f"{completos} de {total} ({(completos / total * 100):.1f}%)" if total else "0",
    )
    c3.metric("Pendientes", total - completos)
    st.progress(completos / total if total else 0)

    st.markdown("---")
    st.subheader("Detalle por Regalo")
    c1, c2 = st.columns(2)
    with c1:
        st.metric(
            "🍗 Pavo",
            f"{con_pavo} de {total} ({(con_pavo / total * 100):.1f}%)" if total else "0",
        )
        st.progress(con_pavo / total if total else 0)
    with c2:
        st.metric(
            "💳 Gift Card",
            f"{con_gc} de {total} ({(con_gc / total * 100):.1f}%)" if total else "0",
        )
        st.progress(con_gc / total if total else 0)

    st.markdown("---")
    st.subheader("Apertura por Compañía")
    if not df.empty and "compania" in df.columns:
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
                "% Completos": st.column_config.ProgressColumn(
                    format="%.1f%%", min_value=0, max_value=100
                ),
                "% Pavo": st.column_config.ProgressColumn(
                    format="%.1f%%", min_value=0, max_value=100
                ),
                "% Gift Card": st.column_config.ProgressColumn(
                    format="%.1f%%", min_value=0, max_value=100
                ),
            },
            hide_index=True,
            use_container_width=True,
        )
    else:
        st.info("No hay datos disponibles para mostrar.")

# ============================================================
# SECCIÓN 3: REPORTES
# ============================================================
elif menu == "📄 Reportes":
    st.header("Reportes Descargables")

    df_empleados = obtener_empleados()
    df_entregas = obtener_entregas()
    df = calcular_estado_entregas(df_empleados, df_entregas)

    if not df.empty:
        df["orden_grupo"] = df["completo"].apply(lambda x: 0 if x else 1)
        df = df.sort_values(["compania", "orden_grupo", "nombre"])

    st.subheader("Vista Previa")
    columnas = ["codigo", "nombre", "compania", "area",
                "tiene_pavo", "tiene_gift_card", "completo"]
    if df.empty:
        st.info("No hay empleados para mostrar.")
    else:
        df_mostrar = df[columnas].copy()
        df_mostrar["tiene_pavo"] = df_mostrar["tiene_pavo"].apply(lambda x: "✅" if x == 1 else "❌")
        df_mostrar["tiene_gift_card"] = df_mostrar["tiene_gift_card"].apply(lambda x: "✅" if x == 1 else "❌")
        df_mostrar["completo"] = df_mostrar["completo"].apply(lambda x: "Completado" if x else "Incompleto")
        st.dataframe(df_mostrar, hide_index=True, use_container_width=True)

    st.markdown("---")

    if not df.empty:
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
