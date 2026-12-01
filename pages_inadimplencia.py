import streamlit as st
import pandas as pd
import hashlib
import pickle
from datetime import datetime
from zoneinfo import ZoneInfo

from services_pipefy import buscar_cards_pipefy

from utils_formatacao import (
    formatar_reais,
    converter_valor_brasileiro,
    converter_data_brasileira
)

CAMPO_VALOR_TICKET = "Valor do ticket R$"
CAMPO_DATA_VENCIMENTO = "Data de vencimento"
CAMPO_PORTE_EMPRESA = "Porte/Tamanho da empresa"

FASE_PAGOU = "Pagou"
FASE_CHURN = "Churn + Encerrar contrato"
FASE_CHURN_AVISO_PREVIO = "Churn - Não pagou o aviso prévio"


def obter_valor_campo(fields, nome_campo):
    for campo in fields:
        if campo["name"] == nome_campo:
            return campo["value"]
    return None


def obter_fase_anterior_ao_pagou(phases_history):
    if not phases_history:
        return "Não identificado"

    fases_ignorar = [
        "Aguardando Pagamento",
        "Follow-Up",
        "Follow up",
        "Follow up - Ultimato",
        "Respondeu",
        "CSM - Reversão"
    ]

    historico = []

    for item in phases_history:
        fase = item.get("phase", {}).get("name")
        entrada = item.get("firstTimeIn") or item.get("lastTimeIn")

        if fase and entrada:
            historico.append({
                "fase": fase,
                "entrada": entrada
            })

    historico = sorted(historico, key=lambda x: x["entrada"])

    for indice, item in enumerate(historico):
        if item["fase"] == FASE_PAGOU:

            historico_anterior = historico[:indice]
            historico_anterior = list(reversed(historico_anterior))

            for fase_anterior in historico_anterior:
                nome_fase = fase_anterior["fase"]

                if nome_fase not in fases_ignorar:
                    return nome_fase

    return "Não identificado"


def obter_data_pagamento(phases_history):
    if not phases_history:
        return None

    for item in phases_history:
        fase = item.get("phase", {}).get("name")

        if fase == FASE_PAGOU:
            data_pagamento = item.get("firstTimeIn") or item.get("lastTimeIn")

            if data_pagamento:
                try:
                    return datetime.fromisoformat(
                        data_pagamento.replace("Z", "+00:00")
                    )
                except:
                    return None

    return None


def obter_faixa_vencimento(data_vencimento):
    dia = data_vencimento.day

    if dia <= 10:
        return "01 a 10"
    elif dia <= 19:
        return "11 a 19"
    else:
        return "20 ao fim do mês"


@st.cache_data(ttl=1800, max_entries=48, show_spinner=False)
def preparar_dados_cards(_cards, mes, ano, versao):
    cards = _cards
    dados_cards = []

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

        porte_empresa = (
            obter_valor_campo(fields, CAMPO_PORTE_EMPRESA)
            or "Não informado"
        )

        if not data_vencimento:
            continue

        if data_vencimento.month != mes or data_vencimento.year != ano:
            continue

        status = "Pendente"
        fase_antes_pagou = ""
        data_pagamento = None
        dias_para_pagar = None

        if fase_atual == FASE_PAGOU:
            status = "Revertido"

            fase_antes_pagou = obter_fase_anterior_ao_pagou(
                node.get("phases_history")
            )

            data_pagamento = obter_data_pagamento(
                node.get("phases_history")
            )

            if data_pagamento:
                dias_para_pagar = (
                    data_pagamento.date()
                    - data_vencimento.date()
                ).days

        elif fase_atual == FASE_CHURN:
            status = "Churn"

        dados_cards.append({
            "Card": node["title"],
            "URL": node.get("url"),
            "Fase atual": fase_atual,
            "Status": status,
            "Fase antes de pagar": fase_antes_pagou,
            "Vencimento": data_vencimento.strftime("%d/%m/%Y"),
            "Data pagamento": data_pagamento.strftime("%d/%m/%Y") if data_pagamento else "",
            "Dias para pagar": dias_para_pagar,
            "Faixa vencimento": obter_faixa_vencimento(data_vencimento),
            "Ticket": valor_ticket,
            "Porte": porte_empresa
        })

    return pd.DataFrame(dados_cards)


def exibir_card_visual(rotulo, valor, cor="azul", variacao=None):
    from html import escape

    paleta = {
        "azul": ("#60A5FA", "#1C293B"),
        "verde": ("#34D399", "#10352B"),
        "amarelo": ("#FBBF24", "#352D1B"),
        "vermelho": ("#F87171", "#382020"),
        "neutro": ("#E5E7EB", "#292929"),
    }
    destaque, fundo = paleta[cor]
    detalhe = ""
    if variacao:
        texto, cor_delta = variacao
        detalhe = (
            f'<div style="font-size:.75rem;color:{paleta[cor_delta][0]};'
            f'margin-top:4px">{escape(texto)}</div>'
        )
    st.markdown(
        f'<div style="background:#222222;border-radius:9px;'
        f'padding:10px 12px;border:1px solid #363636;'
        f'margin-bottom:5px;min-height:78px">'
        f'<div style="font-size:.8rem;color:#BDBDBD"><span style="display:inline-block;width:7px;height:7px;border-radius:50%;background:{destaque};margin-right:6px"></span>{escape(str(rotulo))}</div>'
        f'<div style="font-size:clamp(1rem,1.65vw,1.65rem);font-weight:650;'
        f'color:#F5F5F5;overflow-wrap:anywhere">{escape(str(valor))}</div>'
        f'{detalhe}</div>',
        unsafe_allow_html=True,
    )


def calcular_resumo_visual(df):
    total = len(df)
    revertidos = df[df["Status"] == "Revertido"]
    return {
        "total": total,
        "revertidos": len(revertidos),
        "pendentes": int((df["Status"] == "Pendente").sum()),
        "churn": int((df["Status"] == "Churn").sum()),
        "taxa": len(revertidos) / total * 100 if total else 0,
        "ticket": df["Ticket"].sum(),
        "recuperado": revertidos["Ticket"].sum(),
        "pendente": df.loc[df["Status"] == "Pendente", "Ticket"].sum(),
        "perdido": df.loc[df["Status"] == "Churn", "Ticket"].sum(),
    }


def variacao_mensal(atual, anterior, menor_melhor=False, pontos=False, neutra=False):
    if anterior is None or (not pontos and anterior == 0):
        return ("Sem base comparável", "neutro")
    diferenca = atual - anterior if pontos else (atual - anterior) / abs(anterior) * 100
    seta = "↑" if diferenca > 0 else "↓" if diferenca < 0 else "→"
    unidade = " p.p." if pontos else "%"
    cor = "neutro" if neutra or diferenca == 0 else (
        "verde" if (diferenca < 0 if menor_melhor else diferenca > 0) else "vermelho"
    )
    numero = f"{abs(diferenca):.1f}".replace(".", ",")
    return (f"{seta} {numero}{unidade} vs. mês anterior", cor)


def exibir_metricas_gerais(df, df_anterior=None):
    atual = calcular_resumo_visual(df)
    anterior = calcular_resumo_visual(df_anterior) if df_anterior is not None and not df_anterior.empty else {}

    def delta(chave, **kwargs):
        return variacao_mensal(atual[chave], anterior.get(chave), **kwargs)

    st.subheader("Desempenho da recuperação")
    colunas = st.columns(5)
    for coluna, rotulo, chave, cor, opcoes in zip(
        colunas,
        ["Total do mês", "Total revertido", "Total pendente", "Churn", "Taxa de reversão"],
        ["total", "revertidos", "pendentes", "churn", "taxa"],
        ["azul", "verde", "amarelo", "vermelho", "verde"],
        [{"menor_melhor": True}, {"neutra": True}, {"menor_melhor": True}, {"menor_melhor": True}, {"pontos": True}],
    ):
        with coluna:
            valor = f'{atual[chave]:.1f}%' if chave == "taxa" else atual[chave]
            exibir_card_visual(rotulo, valor, cor, delta(chave, **opcoes))

    st.subheader("Resultado financeiro")
    colunas = st.columns(4)
    for coluna, rotulo, chave, cor, opcoes in zip(
        colunas,
        ["Ticket total", "Ticket revertido", "Ticket pendente", "Ticket perdido"],
        ["ticket", "recuperado", "pendente", "perdido"],
        ["azul", "verde", "amarelo", "vermelho"],
        [{"menor_melhor": True}, {"neutra": True}, {"menor_melhor": True}, {"menor_melhor": True}],
    ):
        with coluna:
            exibir_card_visual(rotulo, formatar_reais(atual[chave]), cor, delta(chave, **opcoes))

    st.caption("Comparativo por mês de vencimento, com a situação atual dos cards. "
               "Meses recentes podem ainda estar em recuperação; variações não representam necessariamente desempenho final.")


@st.cache_data(ttl=1800, max_entries=72, show_spinner=False)
def calcular_perfil_inadimplentes(_cards, mes, ano, janela, versao):
    cards = _cards
    referencia = pd.Timestamp(year=ano, month=mes, day=1)
    inicio = referencia - pd.DateOffset(months=janela)
    fim = referencia + pd.DateOffset(months=1)
    atuais, anteriores = set(), set()
    sem_id = 0
    primeira_data = None
    for card in cards:
        node = card["node"]
        if node.get("ativo_no_pipefy") is False:
            continue
        if (node.get("current_phase") or {}).get("name") == FASE_CHURN_AVISO_PREVIO:
            continue
        data = converter_data_brasileira(obter_valor_campo(node.get("fields") or [], CAMPO_DATA_VENCIMENTO))
        if not data:
            continue
        data = pd.Timestamp(data.date())
        primeira_data = data if primeira_data is None else min(primeira_data, data)
        bruto = node.get("account_id")
        account = str(bruto).strip() if bruto is not None else ""
        if referencia <= data < fim:
            if account:
                atuais.add(account)
            else:
                sem_id += 1
        elif inicio <= data < referencia and account:
            anteriores.add(account)
    return {
        "total": len(atuais), "recentes": len(atuais - anteriores),
        "reincidentes": len(atuais & anteriores), "sem_id": sem_id,
        "cobertura": primeira_data is not None and primeira_data <= inicio,
        "inicio": inicio, "referencia": referencia,
    }


def exibir_perfil_inadimplentes(cards, mes, ano, versao):
    import altair as alt
    st.subheader("Perfil dos inadimplentes")
    janela = st.radio("Período de análise da reincidência", [3, 6, 12],
                      index=1, horizontal=True, format_func=lambda x: f"{x} meses",
                      key="perfil_janela_mensal")
    r = calcular_perfil_inadimplentes(cards, mes, ano, janela, versao)
    if r["sem_id"]:
        st.caption(f'{r["sem_id"]} card(s) sem Account ID no mês, fora da classificação.')
    if not r["cobertura"]:
        st.info("Histórico insuficiente para a janela selecionada. Escolha um período menor ou um mês mais recente.")
        return
    total = r["total"]
    if not total:
        st.info("Nenhum cliente identificado para classificar neste mês.")
        return
    def percentual(n):
        return f"{n / total * 100:.1f}% dos clientes".replace(".", ",")
    c1, c2, c3 = st.columns(3)
    with c1:
        exibir_card_visual("Clientes únicos", total, "neutro", ("Com Account ID", "neutro"))
    with c2:
        exibir_card_visual("Sem atraso recente", r["recentes"], "azul", (percentual(r["recentes"]), "neutro"))
    with c3:
        exibir_card_visual("Reincidentes", r["reincidentes"], "amarelo", (percentual(r["reincidentes"]), "neutro"))
    base = pd.DataFrame({"Perfil": ["Sem atraso recente", "Reincidentes"],
                         "Clientes": [r["recentes"], r["reincidentes"]]})
    base["Percentual"] = base["Clientes"] / total
    grafico = alt.Chart(base).mark_arc(innerRadius=65, outerRadius=100).encode(
        theta=alt.Theta("Clientes:Q"),
        color=alt.Color("Perfil:N", scale=alt.Scale(domain=["Sem atraso recente", "Reincidentes"],
                        range=["#60A5FA", "#FBBF24"]), legend=alt.Legend(title=None, orient="right")),
        tooltip=["Perfil:N", "Clientes:Q", alt.Tooltip("Percentual:Q", format=".1%")],
    )
    centro = alt.Chart(pd.DataFrame({"Total": [total]})).mark_text(fontSize=25, fontWeight="bold", color="#F5F5F5").encode(text="Total:Q")
    st.altair_chart((grafico + centro).properties(height=230), use_container_width=True)
    st.caption(f'Histórico consultado: {r["inicio"]:%m/%Y} a {(r["referencia"] - pd.DateOffset(months=1)):%m/%Y}. '
               "Sem atraso recente significa ausência de registro na janela, não necessariamente pontualidade. "
               "A classificação depende da cobertura e do preenchimento dos IDs no histórico.")


def calcular_eficiencia_regua(df):
    recuperados = df.loc[df["Status"] == "Revertido"].copy()
    dias = pd.to_numeric(recuperados["Dias para pagar"], errors="coerce")
    validos = recuperados.loc[dias.notna() & (dias >= 0) & (dias < float("inf"))].copy()
    validos["Dias para pagar"] = dias.loc[validos.index]
    faixas = ["D+0 a D+4", "D+5 a D+9", "D+10 a D+15", "D+16 a D+29", "D+30 ou mais"]
    validos["Faixa"] = pd.cut(validos["Dias para pagar"], [-1, 4, 9, 15, 29, float("inf")], labels=faixas)
    resumo = validos.groupby("Faixa", observed=False).agg(Quantidade=("Card", "count"), Valor=("Ticket", "sum")).reset_index()
    resumo["Faixa"] = resumo["Faixa"].astype(str)
    return validos, resumo, len(recuperados) - len(validos)


def exibir_eficiencia_regua(df):
    import altair as alt
    st.subheader("Eficiência da régua de cobrança")
    validos, resumo, excluidos = calcular_eficiencia_regua(df)
    total = len(validos)
    if excluidos:
        st.caption(f"{excluidos} card(s) revertido(s) com data ausente ou anterior ao vencimento, fora desta análise.")
    if not total:
        st.info("Não há recuperações com intervalo de pagamento válido neste mês.")
        return
    antes = int((validos["Dias para pagar"] < 5).sum())
    depois = total - antes
    def pct(n):
        return f"{100*n/total:.1f}% das recuperações válidas".replace(".", ",")
    c1, c2, c3 = st.columns(3)
    with c1:
        exibir_card_visual("Antes do D+5", antes, "verde", (pct(antes), "neutro"))
    with c2:
        exibir_card_visual("A partir do D+5", depois, "amarelo", (pct(depois), "neutro"))
    with c3:
        media = f'{validos["Dias para pagar"].mean():.1f}'.replace(".", ",")
        exibir_card_visual("Tempo médio", f"{media} dias", "azul", ("Após o vencimento", "neutro"))
    modo = st.radio("Recuperações por dias de atraso", ["Quantidade", "Valor recuperado (R$)"], horizontal=True, key="regua_modo_mensal")
    campo = "Quantidade" if modo == "Quantidade" else "Valor"
    soma = resumo[campo].sum()
    resumo["Percentual"] = resumo[campo] / soma if soma else 0.0
    resumo["Rótulo"] = [f'{int(v)}' if campo == "Quantidade" else formatar_reais(v) for v in resumo[campo]]
    resumo["Rótulo"] = resumo["Rótulo"] + resumo["Percentual"].map(lambda x: f"  ({x:.1%})".replace(".", ","))
    ordem = resumo["Faixa"].tolist()
    base = alt.Chart(resumo).encode(
        y=alt.Y("Faixa:N", sort=ordem, axis=alt.Axis(title=None, labelLimit=250)),
        x=alt.X(f"{campo}:Q", axis=None, scale=alt.Scale(zero=True)),
        tooltip=["Faixa:N", "Quantidade:Q", alt.Tooltip("Valor:Q", format=",.2f"), alt.Tooltip("Percentual:Q", format=".1%")],
    )
    barras = base.mark_bar(size=18, cornerRadiusEnd=3).encode(
        color=alt.condition(alt.datum.Faixa == ordem[0], alt.value("#34D399"), alt.value("#D4A96A")))
    rotulos = base.mark_text(align="left", dx=6, color="#D1D5DB").encode(text="Rótulo:N")
    st.altair_chart((barras + rotulos).properties(height=155, padding={"right": 160, "left": 5, "top": 5, "bottom": 5}), use_container_width=True)
    st.caption("Referência: vencimento até a entrada na fase Pagou do Pipefy, não necessariamente a data efetiva do pagamento. D+5 indica o prazo previsto de bloqueio, não confirma que houve bloqueio nem sua influência na recuperação.")


@st.cache_data(ttl=1800, max_entries=24, show_spinner=False)
def calcular_desempenho_semanal(_cards, mes, ano, versao, hoje):
    cards = _cards
    import calendar
    from datetime import date, timedelta
    inicio = date(ano, mes, 1)
    fim = date(ano, mes, calendar.monthrange(ano, mes)[1])
    semanas = []
    dia = inicio
    while dia <= min(fim, hoje):
        final = min(fim, dia + timedelta(days=6-dia.weekday()))
        semanas.append({'Inicio': dia, 'Fim': final, 'Semana': f'{dia:%d/%m} a {final:%d/%m}',
                        'Entradas': 0, 'Valor entradas': 0.0, 'Do mes': 0, 'Valor do mes': 0.0,
                        'Anteriores': 0, 'Valor anteriores': 0.0, 'Outras origens': 0, 'Valor outras': 0.0})
        dia = final + timedelta(days=1)
    def data_local(valor):
        if not valor:
            return None
        try:
            t = datetime.fromisoformat(str(valor).replace('Z', '+00:00'))
            if t.tzinfo is None:
                t = t.replace(tzinfo=ZoneInfo('UTC'))
            return t.astimezone(ZoneInfo('America/Sao_Paulo')).date()
        except (ValueError, TypeError):
            t = pd.to_datetime(valor, errors='coerce', utc=True)
            return None if pd.isna(t) else t.tz_convert('America/Sao_Paulo').date()
    def semana(d):
        return next((s for s in semanas if d and s['Inicio'] <= d <= min(s['Fim'], hoje)), None)
    vistos = set()
    sem_data = 0
    for card in cards:
        n = card['node']
        fase = (n.get('current_phase') or {}).get('name')
        if n.get('ativo_no_pipefy') is False or fase == FASE_CHURN_AVISO_PREVIO or n['id'] in vistos:
            continue
        vistos.add(n['id'])
        fields = n.get('fields') or []
        valor = converter_valor_brasileiro(obter_valor_campo(fields, CAMPO_VALOR_TICKET))
        valor = float(valor) if valor is not None and pd.notna(valor) else 0.0
        s = semana(data_local(n.get('created_at')))
        if s is not None:
            s['Entradas'] += 1
            s['Valor entradas'] += valor
        if fase != FASE_PAGOU:
            continue
        datas = [data_local(h.get('lastTimeIn') or h.get('firstTimeIn')) for h in n.get('phases_history') or [] if (h.get('phase') or {}).get('name') == FASE_PAGOU]
        datas = [d for d in datas if d is not None]
        if not datas:
            sem_data += 1
            continue
        s = semana(max(datas))
        if s is None:
            continue
        venc = converter_data_brasileira(obter_valor_campo(fields, CAMPO_DATA_VENCIMENTO))
        origem = (venc.year, venc.month) if venc else None
        if origem == (ano, mes):
            q, v = 'Do mes', 'Valor do mes'
        elif origem and origem < (ano, mes):
            q, v = 'Anteriores', 'Valor anteriores'
        else:
            q, v = 'Outras origens', 'Valor outras'
        s[q] += 1
        s[v] += valor
    df = pd.DataFrame(semanas)
    if not df.empty:
        df['Recuperados'] = df['Do mes'] + df['Anteriores'] + df['Outras origens']
        df['Valor recuperado'] = df['Valor do mes'] + df['Valor anteriores'] + df['Valor outras']
    return df, sem_data


@st.cache_data(ttl=1800, max_entries=24, show_spinner=False)
def calcular_evolucao_pendencias(_cards, mes, ano, versao, hoje):
    import calendar
    from datetime import date, timedelta
    inicio = date(ano, mes, 1)
    fim = min(hoje, date(ano, mes, calendar.monthrange(ano, mes)[1]))
    cortes = []
    dia = inicio
    while dia <= fim:
        final = min(fim, dia + timedelta(days=6-dia.weekday()))
        cortes.append({'Semana': f'{dia:%d/%m} a {final:%d/%m}', 'Fim': final, 'Cards': 0, 'Ticket': 0.0})
        dia = final + timedelta(days=1)
    def instante(v):
        if not v:
            return None
        try:
            t = datetime.fromisoformat(str(v).replace('Z', '+00:00'))
            return (t if t.tzinfo else t.replace(tzinfo=ZoneInfo('UTC'))).astimezone(ZoneInfo('America/Sao_Paulo'))
        except (ValueError, TypeError):
            return None
    vistos = set()
    ambiguos = 0
    invalidos = 0
    for card in _cards:
        n = card['node']
        fase = (n.get('current_phase') or {}).get('name')
        if n.get('ativo_no_pipefy') is False or fase == FASE_CHURN_AVISO_PREVIO or n['id'] in vistos:
            continue
        vistos.add(n['id'])
        criado = instante(n.get('created_at'))
        if criado is None:
            invalidos += 1
            continue
        if criado.date() > fim:
            continue
        eventos = []
        ambiguo = False
        for h in n.get('phases_history') or []:
            nome = (h.get('phase') or {}).get('name')
            if nome not in (FASE_PAGOU, FASE_CHURN):
                continue
            primeira = instante(h.get('firstTimeIn'))
            ultima = instante(h.get('lastTimeIn')) or primeira
            saida = instante(h.get('lastTimeOut'))
            if primeira and ultima and primeira != ultima:
                ambiguo = True
            if primeira:
                eventos.append((primeira, False))
            if ultima and ultima != primeira:
                eventos.append((ultima, False))
            if saida:
                eventos.append((saida, True))
        ambiguos += int(ambiguo)
        eventos.sort(key=lambda e: e[0])
        valor = converter_valor_brasileiro(obter_valor_campo(n.get('fields') or [], CAMPO_VALOR_TICKET))
        valor = float(valor) if valor is not None and pd.notna(valor) else 0.0
        for corte in cortes:
            d = corte['Fim']
            if criado.date() > d:
                continue
            pendente = True
            for t, estado in eventos:
                if t.date() > d:
                    break
                pendente = estado
            if d == hoje:
                pendente = fase not in (FASE_PAGOU, FASE_CHURN)
            if pendente:
                corte['Cards'] += 1
                corte['Ticket'] += valor
    return pd.DataFrame(cortes), ambiguos, invalidos


def exibir_evolucao_pendencias(cards, mes, ano, versao, chave='mensal'):
    import altair as alt
    hoje = datetime.now(ZoneInfo('America/Sao_Paulo')).date()
    df, ambiguos, invalidos = calcular_evolucao_pendencias(cards, mes, ano, versao, hoje)
    if df.empty:
        return
    st.markdown('**Evolução das pendências e reversões**')
    modo = st.radio('Exibir por', ['Quantidade', 'Valor (R$)'], horizontal=True, key=f'pendencias_{chave}')
    campo = 'Cards' if modo == 'Quantidade' else 'Ticket'
    semanal, _ = calcular_desempenho_semanal(cards, mes, ano, versao, hoje)
    # Alinhar pelo inicio da semana: a semana atual pode estar parcial.
    df = df.copy()
    df['InicioSemana'] = df['Semana'].str.split(' a ').str[0]
    semanal = semanal.copy()
    semanal['InicioSemana'] = semanal['Semana'].str.split(' a ').str[0]
    recuperacao = 'Recuperados' if campo == 'Cards' else 'Valor recuperado'
    df = df.merge(semanal[['InicioSemana', recuperacao]], on='InicioSemana', how='left')
    df[recuperacao] = df[recuperacao].fillna(0)
    ordem = df['Semana'].tolist()
    dados = df[['Semana', campo, recuperacao]].rename(columns={campo: 'Saldo pendente', recuperacao: 'Recuperações na semana'}).melt(id_vars='Semana', var_name='Indicador', value_name='Valor')
    dados['Rotulo'] = dados['Valor'].map(lambda v: str(int(v)) if campo == 'Cards' else formatar_reais(v))
    cores = alt.Scale(domain=['Saldo pendente', 'Recuperações na semana'], range=['#FBBF24', '#34D399'])
    base = alt.Chart(dados).encode(x=alt.X('Semana:N', sort=ordem, axis=alt.Axis(title=None, labelAngle=0)), y=alt.Y('Valor:Q', title='Cards' if campo == 'Cards' else 'R$', scale=alt.Scale(domainMin=0)), tooltip=[alt.Tooltip('Semana:N'), alt.Tooltip('Indicador:N'), alt.Tooltip('Rotulo:N', title='Valor')])
    area = base.transform_filter(alt.datum.Indicador == 'Saldo pendente').mark_area(color='#FBBF24', opacity=0.09)
    linha = base.mark_line(strokeWidth=2.5, point=alt.OverlayMarkDef(filled=True, size=65)).encode(color=alt.Color('Indicador:N', scale=cores, legend=alt.Legend(title=None, orient='bottom')))
    texto = base.mark_text(fontSize=12).encode(text='Rotulo:N', color=alt.Color('Indicador:N', scale=cores, legend=None))
    amarelo = texto.transform_filter(alt.datum.Indicador == 'Saldo pendente').mark_text(dy=-13, fontSize=12)
    verde = texto.transform_filter(alt.datum.Indicador == 'Recuperações na semana').mark_text(dy=15, fontSize=12)
    st.altair_chart((area + linha + amarelo + verde).properties(height=240, padding={'top': 22, 'bottom': 18, 'left': 5, 'right': 5}), use_container_width=True)
    st.caption('A linha verde mostra recuperações realizadas em cada semana, não o acumulado, considerando cards atualmente na fase Pagou.')
    st.caption('Saldo estimado ao fim de cada semana, incluindo meses anteriores. Semana atual até hoje, conforme a última sincronização. Valores usam o ticket atual; cards excluídos e aviso prévio não pago não entram. O histórico agregado não registra todas as passagens intermediárias.')
    if ambiguos or invalidos:
        st.caption(f'Na base até o período: {ambiguos} card(s) com múltiplas entradas em fases de encerramento e {invalidos} sem data de criação válida. Saldos históricos podem divergir do saldo real da época.')


def exibir_desempenho_semanal(cards, mes, ano, versao):
    import altair as alt
    st.subheader('Desempenho semanal da cobrança')
    df, sem_data = calcular_desempenho_semanal(cards, mes, ano, versao, datetime.now(ZoneInfo("America/Sao_Paulo")).date())
    if df.empty:
        st.info('Não há semanas decorridas neste mês.')
        return
    c1, c2, c3 = st.columns(3)
    with c1:
        exibir_card_visual('Cards criados no período', int(df['Entradas'].sum()), 'azul')
    with c2:
        exibir_card_visual('Cards recuperados', int(df['Recuperados'].sum()), 'verde')
    with c3:
        exibir_card_visual('Ticket recuperado', formatar_reais(df['Valor recuperado'].sum()), 'verde')
    modo = st.radio('Exibir desempenho por', ['Quantidade', 'Valor (R$)'], horizontal=True, key='semanal_modo')
    dinheiro = modo == 'Valor (R$)'
    ordem = df['Semana'].tolist()
    def grafico(campos, nomes, cores, empilhado):
        dados = df[['Semana'] + campos].rename(columns=dict(zip(campos, nomes))).melt('Semana', var_name='Tipo', value_name='Total')
        dados['Rotulo'] = dados['Total'].map(formatar_reais if dinheiro else lambda x: str(int(x)))
        base = alt.Chart(dados).encode(x=alt.X('Semana:N', sort=ordem, axis=alt.Axis(title=None, labelAngle=0)), y=alt.Y('Total:Q', title='R$' if dinheiro else 'Cards', stack='zero' if empilhado else None), color=alt.Color('Tipo:N', scale=alt.Scale(domain=nomes, range=cores), legend=alt.Legend(title=None, orient='bottom')), tooltip=['Semana:N', alt.Tooltip('Tipo:N', title='Origem' if empilhado else 'Movimentação'), alt.Tooltip('Rotulo:N', title=('Valor recuperado' if empilhado else 'Valor (R$)') if dinheiro else ('Cards recuperados' if empilhado else 'Quantidade de cards'))])
        if not empilhado:
            base = base.encode(xOffset=alt.XOffset('Tipo:N', sort=nomes))
        barras = base.mark_bar()
        if empilhado:
            totais = dados.groupby('Semana', as_index=False)['Total'].sum()
            totais['Rotulo'] = totais['Total'].map(formatar_reais if dinheiro else lambda x: str(int(x)))
            texto = alt.Chart(totais).mark_text(dy=-7, color='#D1D5DB').encode(x=alt.X('Semana:N', sort=ordem), y='Total:Q', text='Rotulo:N')
        else:
            texto = base.mark_text(dy=-7).encode(text='Rotulo:N', color=alt.value('#D1D5DB'))
        st.altair_chart((barras + texto).properties(height=260), use_container_width=True)
    st.markdown('**Entradas x recuperações**')
    grafico(['Valor entradas', 'Valor recuperado'] if dinheiro else ['Entradas', 'Recuperados'], ['Entradas', 'Recuperações'], ['#60A5FA', '#34D399'], False)
    st.markdown('**Origem das recuperações**')
    campos = ['Valor do mes', 'Valor anteriores'] if dinheiro else ['Do mes', 'Anteriores']
    nomes = ['Do próprio mês', 'Meses anteriores']
    cores = ['#34D399', '#60A5FA']
    if df['Outras origens'].sum():
        campos.append('Valor outras' if dinheiro else 'Outras origens')
        nomes.append('Origem futura ou ausente')
        cores.append('#D4A96A')
    grafico(campos, nomes, cores, True)
    tabela = df[['Semana', 'Entradas', 'Do mes', 'Anteriores', 'Outras origens', 'Recuperados', 'Valor entradas', 'Valor recuperado']].copy()
    tabela.loc[len(tabela)] = ['Total'] + [tabela[c].sum() for c in tabela.columns[1:]]
    for c in ['Valor entradas', 'Valor recuperado']:
        tabela[c] = tabela[c].map(formatar_reais)
    tabela = tabela.rename(columns={'Do mes': 'Do próprio mês', 'Anteriores': 'Meses anteriores'})
    if not df['Outras origens'].sum():
        tabela = tabela.drop(columns='Outras origens')
    st.dataframe(tabela, hide_index=True, use_container_width=True)
    st.caption('Referência: criação do card e última entrada na fase Pagou, em horário de Brasília. Considera cards ativos, exclui aviso prévio não pago e usa o ticket atual. Recuperações são de cards atualmente em Pagou; resultados históricos podem mudar com reaberturas. Semana em curso é parcial. Não representa saldo de pendências nem caixa efetivamente recebido.')
    if sem_data:
        st.caption(f'{sem_data} card(s) em Pagou sem data válida na base completa, fora das recuperações semanais.')

    exibir_evolucao_pendencias(cards, mes, ano, versao)

def exibir_metricas_faixa_vencimento(df):
    st.subheader("Tempo médio de pagamento por faixa de vencimento")

    ordem_faixas = ["01 a 10", "11 a 19", "20 ao fim do mês"]

    resumo = (
        df
        .groupby("Faixa vencimento")
        .agg(
            Total=("Card", "count"),
            Pagaram=("Status", lambda x: (x == "Revertido").sum()),
            Pendentes=("Status", lambda x: (x == "Pendente").sum()),
            Churn=("Status", lambda x: (x == "Churn").sum()),
            Ticket_total=("Ticket", "sum"),
            Ticket_revertido=("Ticket", lambda x: x[df.loc[x.index, "Status"] == "Revertido"].sum()),
            Media_dias_para_pagar=("Dias para pagar", "mean")
        )
        .reset_index()
    )

    resumo["Faixa vencimento"] = pd.Categorical(
        resumo["Faixa vencimento"],
        categories=ordem_faixas,
        ordered=True
    )

    resumo = resumo.sort_values("Faixa vencimento")

    resumo["Taxa de pagamento"] = (
        resumo["Pagaram"] / resumo["Total"] * 100
    ).round(1).astype(str) + "%"

    resumo["Média dias para pagar"] = (
        resumo["Media_dias_para_pagar"]
        .fillna(0)
        .round(1)
    )

    resumo["Ticket total"] = resumo["Ticket_total"].apply(formatar_reais)
    resumo["Ticket revertido"] = resumo["Ticket_revertido"].apply(formatar_reais)

    resumo = resumo.drop(
        columns=[
            "Ticket_total",
            "Ticket_revertido",
            "Media_dias_para_pagar"
        ]
    )

    st.dataframe(resumo, use_container_width=True)

    df_revertido = df[df["Status"] == "Revertido"].copy()

    if not df_revertido.empty:
        media_geral = df_revertido["Dias para pagar"].mean()

        st.info(
            f"Em média, os clientes revertidos demoraram "
            f"**{media_geral:.1f} dias** para pagar após o vencimento."
        )


def exibir_metricas_fase_pagamento(df):
    df_revertido = df[df["Status"] == "Revertido"].copy()

    if df_revertido.empty:
        st.info("Ainda não há cards revertidos neste mês.")
        return

    st.subheader("Em qual fase os clientes mais pagaram?")

    resumo_fase = (
        df_revertido
        .groupby("Fase antes de pagar")
        .agg(
            Quantidade=("Card", "count"),
            Ticket_revertido=("Ticket", "sum")
        )
        .reset_index()
        .sort_values("Quantidade", ascending=False)
    )

    import altair as alt

    ordem = resumo_fase["Fase antes de pagar"].tolist()
    base = alt.Chart(resumo_fase).encode(
        y=alt.Y("Fase antes de pagar:N", sort=ordem,
                axis=alt.Axis(title=None, labelLimit=650, labelFontSize=12)),
        x=alt.X("Quantidade:Q", axis=None, scale=alt.Scale(zero=True)),
        tooltip=["Fase antes de pagar:N", "Quantidade:Q"],
    )
    barras = base.mark_bar(color="#34D399", size=17, cornerRadiusEnd=3)
    rotulos = base.mark_text(align="left", dx=6, color="#D1D5DB").encode(
        text="Quantidade:Q"
    )
    st.altair_chart(
        (barras + rotulos).properties(height=max(100, len(ordem) * 28),
                                      padding={"right": 35, "left": 5, "top": 5, "bottom": 5}),
        use_container_width=True,
    )

    resumo_fase["Ticket revertido"] = resumo_fase["Ticket_revertido"].apply(formatar_reais)
    resumo_fase = resumo_fase.drop(columns=["Ticket_revertido"])

    st.dataframe(resumo_fase, use_container_width=True)


def exibir_metricas_porte(df):
    st.subheader("Inadimplência por porte da empresa")

    resumo_porte = (
        df
        .groupby("Porte")
        .agg(
            Total=("Card", "count"),
            Pendentes=("Status", lambda x: (x == "Pendente").sum()),
            Revertidos=("Status", lambda x: (x == "Revertido").sum()),
            Churn=("Status", lambda x: (x == "Churn").sum()),
            Ticket_total=("Ticket", "sum"),
            Ticket_pendente=("Ticket", lambda x: x[df.loc[x.index, "Status"] == "Pendente"].sum()),
            Ticket_revertido=("Ticket", lambda x: x[df.loc[x.index, "Status"] == "Revertido"].sum())
        )
        .reset_index()
    )

    resumo_porte["Taxa de pendência"] = (
        resumo_porte["Pendentes"] / resumo_porte["Total"] * 100
    ).round(1).astype(str) + "%"

    resumo_porte["Taxa de reversão"] = (
        resumo_porte["Revertidos"] / resumo_porte["Total"] * 100
    ).round(1).astype(str) + "%"

    tickets_numericos = resumo_porte["Ticket_total"].copy()
    resumo_porte["Ticket total"] = resumo_porte["Ticket_total"].apply(formatar_reais)
    resumo_porte["Ticket pendente"] = resumo_porte["Ticket_pendente"].apply(formatar_reais)
    resumo_porte["Ticket revertido"] = resumo_porte["Ticket_revertido"].apply(formatar_reais)

    resumo_porte = resumo_porte.drop(
        columns=["Ticket_total", "Ticket_pendente", "Ticket_revertido"]
    )

    resumo_porte = resumo_porte.sort_values("Total", ascending=False)

    def destacar_extremos(coluna):
        valores = tickets_numericos.reindex(coluna.index) if coluna.name == "Ticket total" else coluna
        maior, menor = valores.max(), valores.min()
        if maior == menor:
            return [""] * len(coluna)
        return [
            "color: #F87171; font-weight: bold" if v == maior else
            "color: #34D399; font-weight: bold" if v == menor else ""
            for v in valores
        ]

    tabela = resumo_porte.style.apply(destacar_extremos, subset=["Total", "Ticket total"])
    st.dataframe(tabela, use_container_width=True, hide_index=True)

    porte_mais_devedor = resumo_porte.iloc[0]["Porte"] if not resumo_porte.empty else None

    if porte_mais_devedor:
        st.info(f"O porte com mais inadimplência no mês foi: **{porte_mais_devedor}**.")


def exibir_inadimplencia():
    st.header("Inadimplência")

    hoje = datetime.now(ZoneInfo("America/Sao_Paulo"))

    mes = hoje.month + st.session_state.mes_offset
    ano = hoje.year

    while mes > 12:
        mes -= 12
        ano += 1

    while mes < 1:
        mes += 12
        ano -= 1

    nomes_meses = [
        "Janeiro", "Fevereiro", "Março", "Abril",
        "Maio", "Junho", "Julho", "Agosto",
        "Setembro", "Outubro", "Novembro", "Dezembro"
    ]

    col_mes1, col_mes2, col_mes3 = st.columns([1, 2, 1])

    with col_mes1:
        if st.button("⬅️ Mês anterior"):
            st.session_state.mes_offset -= 1
            st.rerun()

    with col_mes2:
        st.subheader(f"{nomes_meses[mes - 1]}/{ano}")

    with col_mes3:
        if st.button("Próximo mês ➡️"):
            st.session_state.mes_offset += 1
            st.rerun()

    token = st.secrets["PIPEFY_TOKEN"]
    pipe_id = st.secrets["PIPEFY_PIPE_ID"]

    cards = buscar_cards_pipefy(token, pipe_id)
    cards = [card for card in cards if card["node"].get("ativo_no_pipefy") is not False]

    # Uma assinatura por execução; alterações na base invalidam os resultados.
    versao = hashlib.sha256(pickle.dumps(cards, protocol=4)).hexdigest()
    st.caption(f"Cards válidos carregados do Supabase: {len(cards)}")

    # Mantém a data de vencimento como referência do período.
    df_total = preparar_dados_cards(cards, mes, ano, versao)

    if df_total.empty:
        st.warning("Nenhum card encontrado para o mês selecionado.")
        exibir_desempenho_semanal(cards, mes, ano, versao)
        return

    # O histórico permanece no Pipefy, mas a fase abaixo não entra nos cálculos.
    df = df_total[
        df_total["Fase atual"] != FASE_CHURN_AVISO_PREVIO
    ].copy()

    total_cards = len(df_total)
    cards_contabilizados = len(df)
    cards_aviso_previo = total_cards - cards_contabilizados

    st.subheader("Visão geral dos cards")
    col1, col2, col3 = st.columns(3)

    with col1:
        exibir_card_visual("Total de cards", total_cards, "azul")

    with col2:
        exibir_card_visual("Cards contabilizados", cards_contabilizados, "neutro")

    with col3:
        exibir_card_visual("Churn - Aviso prévio não pago", cards_aviso_previo, "neutro")

    st.caption("Referência: data de vencimento no mês selecionado.")

    if df.empty:
        st.info("Todos os cards do período estão na fase de aviso prévio não pago; não há cards contabilizados nos demais indicadores.")
        exibir_desempenho_semanal(cards, mes, ano, versao)
        return

    mes_anterior = mes - 1 if mes > 1 else 12
    ano_anterior = ano if mes > 1 else ano - 1
    df_anterior = preparar_dados_cards(cards, mes_anterior, ano_anterior, versao)
    if not df_anterior.empty:
        df_anterior = df_anterior[
            df_anterior["Fase atual"] != FASE_CHURN_AVISO_PREVIO
        ].copy()

    exibir_metricas_gerais(df, df_anterior)
    exibir_perfil_inadimplentes(cards, mes, ano, versao)
    exibir_eficiencia_regua(df)
    exibir_desempenho_semanal(cards, mes, ano, versao)

    exibir_metricas_faixa_vencimento(df)

    exibir_metricas_fase_pagamento(df)

    exibir_metricas_porte(df)
