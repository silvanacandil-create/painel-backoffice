
import hashlib
import hmac
import json
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import streamlit as st
from streamlit_cookies_controller import CookieController

from pages_dashboard import exibir_dashboard
from pages_fluxo_caixa import render
from pages_inadimplencia import exibir_inadimplencia
from pages_inadimplencia_anual import exibir_inadimplencia_anual
from pages_indicadores_cs import (
    exibir_indicadores_cs,
    preparar_base_indicadores,
)
from services_pipefy import buscar_cards_pipefy
from github_sync import executar_sincronizacao


st.set_page_config(
    page_title="Painel Backoffice",
    page_icon="📊",
    layout="wide",
)


FUSO_HORARIO = ZoneInfo("America/Sao_Paulo")
NOME_COOKIE_LOGIN = "painel_backoffice_login_diario"
USUARIOS = dict(st.secrets["USUARIOS"])


# A assinatura impede que alguém altere manualmente
# o usuário ou a data do cookie.
def _chave_assinatura_login():
    conteudo = json.dumps(
        USUARIOS,
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(
        conteudo.encode("utf-8")
    ).digest()


def _criar_token_login(usuario):
    data_atual = datetime.now(
        FUSO_HORARIO
    ).date().isoformat()

    conteudo = f"{usuario}|{data_atual}"

    assinatura = hmac.new(
        _chave_assinatura_login(),
        conteudo.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    return f"{conteudo}|{assinatura}"


def _validar_token_login(token):
    if not token:
        return None

    try:
        usuario, data_token, assinatura_recebida = (
            token.split("|", 2)
        )
    except ValueError:
        return None

    if usuario not in USUARIOS:
        return None

    data_atual = datetime.now(
        FUSO_HORARIO
    ).date().isoformat()

    if data_token != data_atual:
        return None

    conteudo = f"{usuario}|{data_token}"

    assinatura_esperada = hmac.new(
        _chave_assinatura_login(),
        conteudo.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(
        assinatura_recebida,
        assinatura_esperada,
    ):
        return None

    return usuario


def _segundos_ate_fim_do_dia():
    agora = datetime.now(FUSO_HORARIO)

    proxima_meia_noite = datetime.combine(
        agora.date() + timedelta(days=1),
        datetime.min.time(),
        tzinfo=FUSO_HORARIO,
    )

    return max(
        60,
        int(
            (proxima_meia_noite - agora).total_seconds()
        ),
    )


# O componente mantém a validação no navegador
# mesmo após atualizar ou fechar a aba.
controlador_cookies = CookieController(
    key="cookie_login_backoffice"
)

if "autenticado" not in st.session_state:
    st.session_state.autenticado = False

if "usuario_logado" not in st.session_state:
    st.session_state.usuario_logado = None


# Ao iniciar uma nova sessão, tenta restaurar
# o login válido do mesmo dia.
if not st.session_state.autenticado:
    token_cookie = controlador_cookies.get(
        NOME_COOKIE_LOGIN
    )

    usuario_cookie = _validar_token_login(
        token_cookie
    )

    if usuario_cookie:
        st.session_state.autenticado = True
        st.session_state.usuario_logado = usuario_cookie


area_login = st.empty()

if not st.session_state.autenticado:
    with area_login.container():
        col1, col2, col3 = st.columns([2, 1, 2])

        with col2:
            st.markdown(
                "<br><br>",
                unsafe_allow_html=True,
            )

            st.title("🔐 Painel Backoffice")

            st.caption(
                "A validação será solicitada uma vez "
                "por dia neste navegador."
            )

            with st.form("login_form"):
                usuario = st.text_input(
                    "Usuário",
                    placeholder="Digite seu usuário",
                )

                senha = st.text_input(
                    "Senha",
                    type="password",
                    placeholder="Digite sua senha",
                )

                entrar = st.form_submit_button(
                    "Entrar",
                    width="stretch",
                )

                if entrar:
                    usuario = usuario.strip()

                    if usuario in USUARIOS and hmac.compare_digest(
                        str(senha),
                        str(USUARIOS[usuario]),
                    ):
                        token = _criar_token_login(usuario)

                        controlador_cookies.set(
                            NOME_COOKIE_LOGIN,
                            token,
                            max_age=_segundos_ate_fim_do_dia(),
                            same_site="strict",
                            secure=True,
                        )

                        st.session_state.autenticado = True
                        st.session_state.usuario_logado = usuario

                        area_login.empty()
                        time.sleep(0.5)
                        st.rerun()

                    else:
                        st.error(
                            "Usuário ou senha incorretos."
                        )

    st.stop()

area_login.empty()

if "ultima_atualizacao" not in st.session_state:
    st.session_state.ultima_atualizacao = (
        datetime.now(FUSO_HORARIO)
    )

if "ultimo_refresh" not in st.session_state:
    st.session_state.ultimo_refresh = time.time()

if time.time() - st.session_state.ultimo_refresh > 300:
    st.session_state.ultimo_refresh = time.time()
    st.session_state.ultima_atualizacao = (
        datetime.now(FUSO_HORARIO)
    )
    st.rerun()

if "mes_offset" not in st.session_state:
    st.session_state.mes_offset = 0


st.sidebar.markdown(
    """<style>
    [data-testid="stSidebar"] [data-testid="stSidebarUserContent"] {
        padding-top: 1rem;
        padding-bottom: 1rem;
    }
    [data-testid="stSidebar"] [data-testid="stVerticalBlock"] {
        gap: 0.35rem;
    }
    [data-testid="stSidebar"] h1 {
        font-size: 1.4rem;
        line-height: 1.35;
        padding: 0 0 0.45rem 0;
        margin: 0;
    }
    [data-testid="stSidebar"] button {
        min-height: 2rem;
        padding: 0.2rem 0.5rem;
    }
    [data-testid="stSidebar"] button p {
        font-size: 0.875rem;
    }
    [data-testid="stSidebar"] hr {
        margin: 0.65rem 0 0.8rem;
    }
    [data-testid="stSidebar"] button[kind="primary"] {
        background-color: #193D32;
        border-color: #34D399;
        color: #6EE7B7;
    }
    [data-testid="stSidebar"] button[kind="primary"] p {
        color: #6EE7B7;
    }
    </style>""",
    unsafe_allow_html=True,
)
st.sidebar.title("📊 Backoffice")
st.sidebar.caption("Gestão e inteligência financeira")
st.sidebar.divider()

if "pagina_backoffice" not in st.session_state:
    st.session_state.pagina_backoffice = "Dashboard"


def selecionar_pagina(nome):
    st.session_state.pagina_backoffice = nome


def botao_menu(rotulo, destino):
    st.sidebar.button(
        rotulo,
        key=f"menu_{destino}",
        type="primary" if st.session_state.pagina_backoffice == destino else "secondary",
        use_container_width=True,
        on_click=selecionar_pagina,
        args=(destino,),
    )


st.sidebar.caption("VISÃO EXECUTIVA")
botao_menu("📊 Dashboard", "Dashboard")
st.sidebar.caption("FINANCEIRO")
botao_menu("💰 Fluxo de Caixa", "Fluxo de Caixa")
st.sidebar.caption("INADIMPLÊNCIA")
botao_menu("📅 Visão Mensal", "Inadimplência Mensal")
botao_menu("📈 Visão Anual", "Inadimplência Anual")
botao_menu("👥 Indicadores para CS", "Indicadores para CS")
st.sidebar.divider()
st.sidebar.caption(f"Usuário: {st.session_state.usuario_logado}")

if st.sidebar.button(
    "🚪 Sair",
    use_container_width=True,
):
    controlador_cookies.remove(
        NOME_COOKIE_LOGIN
    )

    st.session_state.autenticado = False
    st.session_state.usuario_logado = None
    st.session_state.modo_apresentacao = False

    time.sleep(0.5)
    st.rerun()

pagina = st.session_state.pagina_backoffice


if "modo_apresentacao" not in st.session_state:
    st.session_state.modo_apresentacao = False


def alternar_apresentacao():
    st.session_state.modo_apresentacao = not st.session_state.modo_apresentacao


apresentando = st.session_state.modo_apresentacao
if apresentando:
    st.markdown("""<style>
    [data-testid="stSidebar"],
    [data-testid="stSidebarCollapsedControl"],
    [data-testid="collapsedControl"] {display: none !important;}
    </style>""", unsafe_allow_html=True)

col_titulo, col_apresentacao = st.columns([4, 1], vertical_alignment="center")
with col_titulo:
    st.title("📊 Painel Backoffice")
with col_apresentacao:
    st.button(
        "Sair da apresentação" if apresentando else "⛶ Apresentar",
        key="alternar_modo_apresentacao",
        on_click=alternar_apresentacao,
        use_container_width=True,
    )

def atualizar_painel(completa=False, confirmar_ids=None):
    with st.spinner("Executando atualização pelo GitHub Actions..."):
        try:
            executar_sincronizacao(completa=completa, confirmar_ids=confirmar_ids)
        except Exception as erro:
            st.error(f"Não foi possível confirmar a atualização: {erro}")
            return False
    buscar_cards_pipefy.clear()
    preparar_base_indicadores.clear()
    st.session_state.ultimo_refresh = time.time()
    st.session_state.ultima_atualizacao = datetime.now(FUSO_HORARIO)
    return True

if not apresentando:
    col_atualizar, col_horario, col_completa = st.columns([1, 2.7, 1], vertical_alignment="center")
    with col_atualizar:
        if st.button("🔄 Atualizar agora"):
            if atualizar_painel():
                st.session_state.mensagem_sincronizacao = True
                st.rerun()
    with col_completa:
        if st.button("🔄 Atualização completa"):
            if atualizar_painel(completa=True):
                st.session_state.conferir_ausentes = True
                st.session_state.mensagem_sincronizacao = True
                st.rerun()
    with col_horario:
        st.caption("Última atualização: " + st.session_state.ultima_atualizacao.strftime("%d/%m/%Y %H:%M:%S"))
    if st.session_state.pop("mensagem_sincronizacao", None):
        st.success("Atualização concluída e indicadores recarregados.")
    if st.session_state.get("conferir_ausentes"):
        cards = buscar_cards_pipefy(st.secrets["PIPEFY_TOKEN"], st.secrets["PIPEFY_PIPE_ID"])
        pendentes = {str(c["node"]["id"]): c["node"] for c in cards
                     if c["node"].get("ativo_no_pipefy") is not False and c["node"].get("primeira_ausencia_em")}
        if pendentes:
            with st.expander("Confirmar exclusões encontradas", expanded=True):
                st.warning("Selecione somente cards cuja exclusão você confirmou no Pipefy. Os demais seguem a regra de seis dias.")
                selecionados = st.multiselect("Cards ausentes", list(pendentes), format_func=lambda i: f"{pendentes[i].get('title')} — ID {i}")
                if st.button("Confirmar desativação", disabled=not selecionados):
                    if atualizar_painel(completa=True, confirmar_ids=selecionados):
                        st.session_state.conferir_ausentes = False
                        st.session_state.mensagem_sincronizacao = True
                        st.rerun()
                if st.button("Fechar conferência"):
                    st.session_state.conferir_ausentes = False
                    st.rerun()
        else:
            st.info("Nenhuma ausência pendente de confirmação.")
            st.session_state.conferir_ausentes = False


if pagina == "Dashboard":
    with st.spinner("Preparando os indicadores financeiros..."):
        exibir_dashboard()

elif pagina == "Fluxo de Caixa":
    render()

elif pagina == "Inadimplência Mensal":
    exibir_inadimplencia()

elif pagina == "Inadimplência Anual":
    exibir_inadimplencia_anual()

elif pagina == "Indicadores para CS":
    exibir_indicadores_cs()
