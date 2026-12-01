import streamlit as st
import pandas as pd
import altair as alt
import hashlib
import pickle
from pages_inadimplencia import (exibir_card_visual, calcular_perfil_inadimplentes, calcular_eficiencia_regua)
from datetime import datetime
from zoneinfo import ZoneInfo

from services_pipefy import buscar_cards_pipefy
from utils_formatacao import (
    formatar_reais,
    converter_valor_brasileiro,
    converter_data_brasileira,
)

CAMPO_VALOR_TICKET = "Valor do ticket R$"
CAMPO_DATA_VENCIMENTO = "Data de vencimento"

FASE_PAGOU = "Pagou"
FASE_CHURN = "Churn + Encerrar contrato"
FASE_CHURN_AVISO_PREVIO = "Churn - Não pagou o aviso prévio"

COLUNAS = [
    "Card", "Fase atual", "Status", "Vencimento", "Mês", "Mês número",
    "Ticket", "Data pagamento", "Dias para pagar",
]


def obter_valor_campo(fields, nome_campo):
    for campo in fields or []:
        if campo.get("name") == nome_campo:
            return campo.get("value")
    return None


def obter_data_pagamento(phases_history):
    if not phases_history:
        return None
    for item in phases_history:
        fase = (item.get("phase") or {}).get("name")
        if fase == FASE_PAGOU:
            data_pagamento = item.get("firstTimeIn") or item.get("lastTimeIn")
            if data_pagamento:
                try:
                    return datetime.fromisoformat(data_pagamento.replace("Z", "+00:00"))
                except (TypeError, ValueError):
                    return None
    return None


@st.cache_data(ttl=1800, max_entries=12, show_spinner=False)
def preparar_dados_anual(_cards, ano, versao):
    cards = _cards
    dados = []
    for card in cards:
        node = card["node"]
        fase_atual = node["current_phase"]["name"]
        fields = node["fields"]

        valor_ticket = converter_valor_brasileiro(
            obter_valor_campo(fields, CAMPO_VALOR_TICKET)
        )
        data_vencimento = converter_data_brasileira(
            obter_valor_campo(fields, CAMPO_DATA_VENCIMENTO)
        )
        if not data_vencimento or data_vencimento.year != ano:
            continue

        status = "Pendente"
        data_pagamento = None
        dias_para_pagar = None
        if fase_atual == FASE_PAGOU:
            status = "Revertido"
            data_pagamento = obter_data_pagamento(node.get("phases_history"))
            if data_pagamento:
                dias_para_pagar = (data_pagamento.date() - data_vencimento.date()).days
        elif fase_atual == FASE_CHURN:
            status = "Churn"
        elif fase_atual == FASE_CHURN_AVISO_PREVIO:
            status = "Aviso prévio não pago"

        dados.append({
            "Card": node["title"],
            "Fase atual": fase_atual,
            "Status": status,
            "Vencimento": data_vencimento,
            "Mês": data_vencimento.strftime("%m/%Y"),
            "Mês número": data_vencimento.month,
            "Ticket": valor_ticket,
            "Data pagamento": data_pagamento,
            "Dias para pagar": dias_para_pagar,
        })
    return pd.DataFrame(dados, columns=COLUNAS)


def exibir_visao_geral(df_total, df_contabilizado):
    st.subheader("Visão geral dos cards")
    total = len(df_total)
    contabilizados = len(df_contabilizado)
    excluidos = total - contabilizados
    col1, col2, col3 = st.columns(3)
    with col1:
        exibir_card_visual("Total de cards", total, 'neutro')
    with col2:
        exibir_card_visual("Cards contabilizados", contabilizados, 'neutro')
    with col3:
        exibir_card_visual("Churn - Aviso prévio não pago", excluidos, 'vermelho')
    st.caption("Referência: data de vencimento no ano selecionado. A fase de aviso prévio não pago permanece no Pipefy, mas não entra nos demais indicadores.")


def exibir_metricas_anuais(df):
    total_cards = len(df)
    total_revertido = int((df["Status"] == "Revertido").sum())
    total_pendente = int((df["Status"] == "Pendente").sum())
    total_churn = int((df["Status"] == "Churn").sum())

    ticket_total = df["Ticket"].sum()
    ticket_revertido = df.loc[df["Status"] == "Revertido", "Ticket"].sum()
    ticket_pendente = df.loc[df["Status"] == "Pendente", "Ticket"].sum()
    ticket_churn = df.loc[df["Status"] == "Churn", "Ticket"].sum()

    taxa_reversao_qtd = (total_revertido / total_cards * 100) if total_cards else 0
    taxa_reversao_ticket = (ticket_revertido / ticket_total * 100) if ticket_total else 0

    col1, col2, col3, col4 = st.columns(4)
    with col1:
        exibir_card_visual("Total inadimplente", total_cards, 'neutro')
    with col2:
        exibir_card_visual("Revertidos", total_revertido, 'verde')
    with col3:
        exibir_card_visual("Pendentes", total_pendente, 'amarelo')
    with col4:
        exibir_card_visual("Churn", total_churn, 'vermelho')

    st.divider()
    col5, col6, col7, col8 = st.columns(4)
    with col5:
        exibir_card_visual("Ticket total", formatar_reais(ticket_total), 'neutro')
    with col6:
        exibir_card_visual("Ticket revertido", formatar_reais(ticket_revertido), 'verde')
    with col7:
        exibir_card_visual("Ticket pendente", formatar_reais(ticket_pendente), 'amarelo')
    with col8:
        exibir_card_visual("Ticket perdido", formatar_reais(ticket_churn), 'vermelho')

    st.divider()
    col9, col10 = st.columns(2)
    with col9:
        exibir_card_visual("Taxa reversão por quantidade", f"{taxa_reversao_qtd:.1f}%", 'verde')
    with col10:
        exibir_card_visual("Taxa reversão por ticket", f"{taxa_reversao_ticket:.1f}%", 'verde')


def exibir_comparativo_mensal(df):
    st.subheader("Comparação mês a mês")
    resumo = (
        df.groupby(["Mês número", "Mês"])
        .agg(
            Total=("Card", "count"),
            Revertidos=("Status", lambda x: (x == "Revertido").sum()),
            Pendentes=("Status", lambda x: (x == "Pendente").sum()),
            Churn=("Status", lambda x: (x == "Churn").sum()),
            Ticket_total=("Ticket", "sum"),
            Ticket_revertido=("Ticket", lambda x: x[df.loc[x.index, "Status"] == "Revertido"].sum()),
            Ticket_pendente=("Ticket", lambda x: x[df.loc[x.index, "Status"] == "Pendente"].sum()),
            Media_dias_para_pagar=("Dias para pagar", "mean"),
        )
        .reset_index()
        .sort_values("Mês número")
    )

    resumo["Taxa reversão qtd"] = (
        resumo["Revertidos"] / resumo["Total"] * 100
    ).round(1).astype(str) + "%"
    resumo["Taxa reversão ticket"] = (
        resumo["Ticket_revertido"] / resumo["Ticket_total"] * 100
    ).fillna(0).round(1).astype(str) + "%"
    resumo["Média dias p/ pagar"] = resumo["Media_dias_para_pagar"].apply(lambda v: f"{v:.1f}".replace(".", ",") if pd.notna(v) else "—")
    resumo["Ticket total"] = resumo["Ticket_total"].apply(formatar_reais)
    resumo["Ticket revertido"] = resumo["Ticket_revertido"].apply(formatar_reais)
    resumo["Ticket pendente"] = resumo["Ticket_pendente"].apply(formatar_reais)

    tabela = resumo[[
        "Mês", "Total", "Revertidos", "Pendentes", "Churn",
        "Taxa reversão qtd", "Taxa reversão ticket", "Ticket total",
        "Ticket revertido", "Ticket pendente", "Média dias p/ pagar",
    ]]
    hoje = datetime.now(ZoneInfo("America/Sao_Paulo"))
    periodos = pd.to_datetime(resumo["Mês"], format="%m/%Y")
    mes_atual = pd.Timestamp(hoje.year, hoje.month, 1)
    meses_completos = periodos < mes_atual
    meses_maduros = periodos < mes_atual - pd.DateOffset(months=1)
    criterios = {
        "Total": (resumo["Total"], True),
        "Churn": (resumo["Churn"], True),
        "Taxa reversão qtd": ((resumo["Revertidos"] / resumo["Total"] * 100).round(1), False),
        "Taxa reversão ticket": ((resumo["Ticket_revertido"] / resumo["Ticket_total"].replace(0, float("nan")) * 100).round(1), False),
        "Ticket total": (resumo["Ticket_total"].round(2), True),
        "Média dias p/ pagar": (resumo["Media_dias_para_pagar"].round(1), True),
    }
    estilos = pd.DataFrame("", index=tabela.index, columns=tabela.columns)
    for coluna, (valores, menor_melhor) in criterios.items():
        elegiveis = meses_completos if coluna in ("Total", "Ticket total") else meses_maduros
        validos = valores[elegiveis].dropna()
        distintos = sorted(validos.unique(), reverse=not menor_melhor)
        if len(distintos) < 2:
            continue
        melhores = distintos[:min(2, len(distintos) - 1)]
        pior = distintos[-1]
        estilos.loc[validos[validos.isin(melhores)].index, coluna] = "color: #6ee7b7; font-weight: bold"
        estilos.loc[validos[validos == pior].index, coluna] = "color: #fca5a5; font-weight: bold"
    st.dataframe(tabela.style.apply(lambda _: estilos, axis=None), use_container_width=True, hide_index=True)
    st.caption("🟢 Dois melhores resultados distintos · 🔴 Pior resultado. Total e ticket: meses completos. Churn, reversão e tempo médio: após o fim do mês seguinte ao vencimento. Empates recebem a mesma cor. Resultados podem mudar; não há fechamento formal.")

    st.subheader("Evolução do ticket inadimplente")
    grafico_ticket = resumo.set_index("Mês")[[
        "Ticket_total", "Ticket_revertido", "Ticket_pendente",
    ]].rename(columns={
        "Ticket_total": "Ticket total",
        "Ticket_revertido": "Ticket revertido",
        "Ticket_pendente": "Ticket pendente",
    })
    exibir_linhas(grafico_ticket, ["#60A5FA", "#34D399", "#FBBF24"], "R$")

    st.subheader("Evolução da quantidade de cards")
    grafico_qtd = resumo.set_index("Mês")[["Total", "Revertidos", "Pendentes", "Churn"]]
    exibir_linhas(grafico_qtd, ["#60A5FA", "#34D399", "#FBBF24", "#F87171"], "Cards")


def exibir_inadimplencia_anual():
    st.header("Inadimplência Anual")
    hoje = datetime.now(ZoneInfo("America/Sao_Paulo"))
    anos = list(range(2025, max(2030, hoje.year) + 1))
    ano = st.selectbox(
        "Selecione o ano:",
        anos,
        index=anos.index(hoje.year) if hoje.year in anos else 0,
    )
    token = st.secrets["PIPEFY_TOKEN"]
    pipe_id = st.secrets["PIPEFY_PIPE_ID"]
    cards = buscar_cards_pipefy(token, pipe_id)
    cards = [c for c in cards if c["node"].get("ativo_no_pipefy") is not False]
    versao = hashlib.sha256(pickle.dumps(cards, protocol=4)).hexdigest()
    st.caption(f"Cards ativos na base sincronizada: {len(cards)}")

    df_total = preparar_dados_anual(cards, ano, versao)
    df = df_total[df_total["Fase atual"] != FASE_CHURN_AVISO_PREVIO].copy()
    exibir_visao_geral(df_total, df)

    if df.empty:
        if df_total.empty:
            st.warning(f"Nenhum card encontrado para {ano}.")
        else:
            st.info("Todos os cards do ano estão na fase de aviso prévio não pago; não há cards contabilizados nos indicadores.")
        return

    st.divider()
    exibir_metricas_anuais(df)
    st.divider()
    exibir_comparativo_mensal(df)

    st.divider()
    exibir_analises_anuais(df, cards, ano, versao)


def exibir_linhas(tabela, cores, unidade, percentual=False):
    ordem = tabela.index.tolist()
    series = tabela.columns.tolist()
    dados = tabela.reset_index().melt(id_vars="Mês", var_name="Indicador", value_name="Valor").dropna(subset=["Valor"])
    base = alt.Chart(dados).encode(
        x=alt.X("Mês:N", sort=ordem, axis=alt.Axis(title=None, labelAngle=0)),
        y=alt.Y("Valor:Q", title=unidade, scale=alt.Scale(domain=[0,100]) if percentual else alt.Scale(zero=True)),
        color=alt.Color("Indicador:N", scale=alt.Scale(domain=series, range=cores), legend=alt.Legend(orient="bottom", title=None)),
        tooltip=["Mês:N", "Indicador:N", alt.Tooltip("Valor:Q", format=".1f" if percentual else ",.2f")])
    st.altair_chart(base.mark_line(point=True, strokeWidth=2).properties(height=240), use_container_width=True)


def exibir_analises_anuais(df, cards, ano, versao):
    st.subheader("Evolução das taxas de reversão")
    taxas, eficiencia = [], []
    for mes, grupo in df.groupby("Mês número", sort=True):
        rotulo = f"{mes:02d}/{ano}"
        pagos = grupo[grupo["Status"] == "Revertido"]
        ticket = grupo["Ticket"].sum()
        taxas.append({"Mês": rotulo, "Por quantidade": 100*len(pagos)/len(grupo), "Por ticket": 100*pagos["Ticket"].sum()/ticket if ticket else None})
        validos, _, excluidos = calcular_eficiencia_regua(grupo)
        if len(validos):
            antes = 100*(validos["Dias para pagar"] < 5).mean()
            eficiencia.append({"Mês": rotulo, "Antes do D+5": antes, "A partir do D+5": 100-antes, "Tempo médio (dias)": validos["Dias para pagar"].mean(), "Recuperações válidas": len(validos), "Datas excluídas": excluidos})
    exibir_linhas(pd.DataFrame(taxas).set_index("Mês"), ["#34D399", "#60A5FA"], "%", True)
    st.caption("Coortes por vencimento, conforme situação atual dos cards. Meses recentes podem mudar.")
    st.divider()
    st.subheader("Evolução da reincidência")
    janela = st.radio("Janela de reincidência", [3,6,12], index=1, horizontal=True, format_func=lambda n: f"{n} meses", key="perfil_janela_anual")
    linhas, totais, insuficientes = [], [], []
    for mes in sorted(df["Mês número"].unique()):
        rotulo = f"{mes:02d}/{ano}"
        r = calcular_perfil_inadimplentes(cards, int(mes), ano, janela, versao)
        if not r["cobertura"]:
            insuficientes.append(rotulo)
            continue
        if not r["total"]:
            continue
        totais.append({"Mês": rotulo, "Total": r["total"], "Cards sem ID": r["sem_id"]})
        for ordem, (perfil, chave) in enumerate([("Sem atraso recente", "recentes"), ("Reincidentes", "reincidentes")]):
            linhas.append({"Mês": rotulo, "Perfil": perfil, "Clientes": r[chave], "Ordem": ordem, "Percentual": r[chave]/r["total"]})
    if linhas:
        dados = pd.DataFrame(linhas)
        total = pd.DataFrame(totais)
        meses = total["Mês"].tolist()
        base = alt.Chart(dados).encode(x=alt.X("Mês:N", sort=meses, axis=alt.Axis(title=None,labelAngle=0)), y=alt.Y("Clientes:Q", stack="zero", title="Clientes"), order=alt.Order("Ordem:Q"))
        barras = base.mark_bar(size=32).encode(color=alt.Color("Perfil:N", scale=alt.Scale(domain=["Sem atraso recente","Reincidentes"],range=["#60A5FA","#D4A96A"]),legend=alt.Legend(orient="bottom",title=None)),tooltip=["Mês:N","Perfil:N","Clientes:Q",alt.Tooltip("Percentual:Q",format=".1%")])
        # Center labels in each stacked segment using explicit cumulative coordinates.
        dados["Centro"] = dados.groupby("Mês")["Clientes"].cumsum()-dados["Clientes"]/2
        textos = alt.Chart(dados).transform_filter(alt.datum.Clientes > 0).mark_text(color="#FFFFFF",fontSize=11).encode(x=alt.X("Mês:N",sort=meses),y=alt.Y("Centro:Q",title="Clientes"),text="Clientes:Q")
        topo = alt.Chart(total).mark_text(dy=-8,color="#D1D5DB").encode(x=alt.X("Mês:N",sort=meses),y=alt.Y("Total:Q",title="Clientes"),text="Total:Q")
        st.altair_chart((barras+textos+topo).properties(height=270,padding={"top":20,"bottom":5,"left":5,"right":5}),use_container_width=True)
        st.caption(f"{int(total['Cards sem ID'].sum())} card(s) sem Account ID nos meses exibidos, fora da classificação. Clientes distintos por mês; não somar como clientes únicos do ano.")
    else:
        st.info("Sem meses com histórico suficiente e clientes identificados.")
    if insuficientes:
        st.caption("Histórico insuficiente para a janela: " + ", ".join(insuficientes))
    st.caption("Sem atraso recente significa ausência de registro nos meses anteriores da janela, não necessariamente pontualidade.")
    st.divider()
    st.subheader("Evolução da eficiência da régua")
    if eficiencia:
        e = pd.DataFrame(eficiencia).set_index("Mês")
        exibir_linhas(e[["Antes do D+5","A partir do D+5"]], ["#34D399","#FBBF24"], "%", True)
        exibir_linhas(e[["Tempo médio (dias)"]], ["#60A5FA"], "Dias")
        st.dataframe(e.reset_index().round(1), hide_index=True, use_container_width=True)
    else:
        st.info("Sem recuperações com datas válidas.")
    st.caption("Percentuais sobre recuperações com intervalo válido. Vencimento até entrada na fase Pagou; D+5 é o prazo previsto de bloqueio, não evidência de bloqueio efetivo.")
