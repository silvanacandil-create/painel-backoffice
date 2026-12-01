import hashlib
import pickle
from datetime import datetime
from zoneinfo import ZoneInfo

import altair as alt
import pandas as pd
import streamlit as st

from pages_inadimplencia import (
    buscar_cards_pipefy, preparar_dados_cards, calcular_resumo_visual,
    calcular_perfil_inadimplentes, calcular_eficiencia_regua,
    calcular_desempenho_semanal, exibir_card_visual, variacao_mensal,
    formatar_reais, FASE_CHURN_AVISO_PREVIO, exibir_evolucao_pendencias,
)

MESES = ['Janeiro','Fevereiro','Março','Abril','Maio','Junho','Julho','Agosto','Setembro','Outubro','Novembro','Dezembro']
CORES = ['#34D399', '#D4A96A', '#F87171']


def _pct(n, d):
    return f'{100*n/d:.1f}%'.replace('.', ',') if d else '—'


def _rosca(titulo, nomes, valores, centro, legenda, dinheiro=False):
    st.markdown(f'**{titulo}**')
    dados = pd.DataFrame({'Situação': nomes, 'Total': valores})
    dados['Valor'] = dados['Total'].map(formatar_reais if dinheiro else lambda x: str(int(x)))
    if sum(valores) > 0 and min(valores) >= 0:
        arco = alt.Chart(dados).mark_arc(innerRadius=74, outerRadius=91).encode(
            theta='Total:Q', color=alt.Color('Situação:N', scale=alt.Scale(domain=nomes, range=CORES), legend=None),
            tooltip=['Situação:N', alt.Tooltip('Valor:N', title='Valor' if dinheiro else 'Cards')])
        texto = alt.Chart(pd.DataFrame({'texto':[centro]})).mark_text(fontSize=24, fontWeight='bold', color='#F5F5F5').encode(text='texto:N')
        subtitulo = alt.Chart(pd.DataFrame({'texto':[legenda]})).mark_text(dy=23, fontSize=12, color='#BDBDBD').encode(text='texto:N')
        st.altair_chart((arco+texto+subtitulo).properties(height=260), use_container_width=True)
    else:
        st.caption('Sem distribuição positiva disponível.')
    linhas = ''.join(
        f'<div style="display:flex;align-items:center;justify-content:space-between;gap:1.5rem;padding:3px 0;font-size:.85rem"><span style="color:#BDBDBD"><span style="color:{cor}">●</span> {nome}</span><b style="white-space:nowrap">{valor}</b></div>'
        for nome, valor, cor in zip(nomes, dados['Valor'], CORES)
    )
    st.markdown(f'<div style="max-width:300px;margin:-12px auto 12px auto;padding:0 8px">{linhas}</div>', unsafe_allow_html=True)


def _barras(df, eixo, ordem, campos, nomes, titulo):
    dados = df[[eixo]+campos].rename(columns=dict(zip(campos, nomes))).melt(eixo, var_name='Tipo', value_name='Cards')
    base = alt.Chart(dados).encode(x=alt.X(f'{eixo}:N', sort=ordem, axis=alt.Axis(title=None,labelAngle=0)), y=alt.Y('Cards:Q', title=None, scale=alt.Scale(zero=True)), color=alt.Color('Tipo:N', scale=alt.Scale(domain=nomes,range=['#60A5FA','#34D399']), legend=alt.Legend(title=None,orient='bottom')), tooltip=[f'{eixo}:N','Tipo:N','Cards:Q'])
    st.markdown(f'**{titulo}**')
    camadas = []
    for nome, deslocamento in zip(nomes, [-19, 19]):
        grupo = base.transform_filter(alt.datum.Tipo == nome)
        camadas.extend([grupo.mark_bar(size=32, xOffset=deslocamento), grupo.mark_text(dy=-7, xOffset=deslocamento).encode(text='Cards:Q', color=alt.value('#D1D5DB'))])
    st.altair_chart(alt.layer(*camadas).properties(height=220), use_container_width=True)


def exibir_dashboard():
    hoje = datetime.now(ZoneInfo('America/Sao_Paulo')).date()
    atual = pd.Timestamp(hoje.replace(day=1))
    if 'dashboard_periodo' not in st.session_state:
        st.session_state.dashboard_periodo = atual.date()
    ref = min(pd.Timestamp(st.session_state.dashboard_periodo), atual)
    st.header('Visão executiva')
    st.caption('Gestão e inteligência financeira')
    a,b,c,d = st.columns([1,2,1,1])
    with a:
        if st.button('⬅️ Mês anterior',key='dash_anterior'):
            st.session_state.dashboard_periodo = (ref-pd.DateOffset(months=1)).date(); st.rerun()
    with b:
        st.subheader(f'{MESES[ref.month-1]}/{ref.year}')
    with c:
        if st.button('Próximo mês ➡️',key='dash_proximo',disabled=ref>=atual):
            st.session_state.dashboard_periodo = (ref+pd.DateOffset(months=1)).date(); st.rerun()
    with d:
        if st.button('Mês atual',key='dash_atual'):
            st.session_state.dashboard_periodo = atual.date(); st.rerun()
    cards = [c for c in buscar_cards_pipefy(st.secrets['PIPEFY_TOKEN'],st.secrets['PIPEFY_PIPE_ID']) if c['node'].get('ativo_no_pipefy') is not False]
    versao = hashlib.sha256(pickle.dumps(cards,protocol=4)).hexdigest()
    def base(p):
        df = preparar_dados_cards(cards,p.month,p.year,versao)
        return df.loc[df['Fase atual']!=FASE_CHURN_AVISO_PREVIO].copy() if not df.empty else pd.DataFrame(columns=['Status','Ticket','Dias para pagar','Card'])
    df = base(ref)
    r = calcular_resumo_visual(df)
    anterior = base(ref-pd.DateOffset(months=1))
    ant = calcular_resumo_visual(anterior) if not anterior.empty else {}
    if not r['total']:
        st.caption('Sem cards contabilizados no período.')
    elif ref == atual:
        st.info('Em recuperação — resultado provisório.')
    elif r['pendentes']:
        st.warning(f"Em fechamento — {r['pendentes']} card(s) pendente(s).")
    else:
        st.success('Sem pendências — não implica confirmação formal do fechamento.')
    st.subheader('Inadimplência em números')
    for col,rotulo,chave,cor,opts in zip(st.columns(4),['Ticket inadimplente','Ticket recuperado','Taxa de reversão','Ticket pendente'],['ticket','recuperado','taxa','pendente'],['azul','verde','verde','amarelo'],[{'menor_melhor':True},{'neutra':True},{'pontos':True},{'menor_melhor':True}]):
        with col:
            valor = _pct(r['revertidos'],r['total']) if chave=='taxa' else formatar_reais(r[chave])
            exibir_card_visual(rotulo,valor,cor,variacao_mensal(r[chave],ant.get(chave),**opts) if r['total'] else None)
    st.caption('Por mês de vencimento, considerando a situação atual dos cards. Comparativo com o mês anterior; períodos em andamento são provisórios.')
    a,b=st.columns(2)
    with a:
        _rosca('Situação dos inadimplentes',['Revertidos','Pendentes','Churn'],[r['revertidos'],r['pendentes'],r['churn']],str(r['total']),'Cards')
    with b:
        _rosca('Distribuição financeira',['Recuperado','Pendente','Perdido'],[r['recuperado'],r['pendente'],r['perdido']],_pct(r['recuperado'],r['ticket']),'Recuperado',True)
    st.divider()
    evol=[]
    for i in range(5,-1,-1):
        p=ref-pd.DateOffset(months=i)
        rr=calcular_resumo_visual(base(p))
        evol.append({'Mês':p.strftime('%m/%Y'),'Inadimplentes':rr['total'],'Revertidos':rr['revertidos']})
    ev=pd.DataFrame(evol)
    _barras(ev,'Mês',ev['Mês'].tolist(),['Inadimplentes','Revertidos'],['Inadimplentes','Revertidos'],'Evolução da inadimplência — últimos 6 meses')
    st.caption('Meses sem registros aparecem com zero; isso não comprova cobertura histórica.')
    st.divider()
    st.subheader('Inteligência de cobrança')
    perfil=calcular_perfil_inadimplentes(cards,ref.month,ref.year,6,versao)
    validos,_,excluidos=calcular_eficiencia_regua(df)
    a,b=st.columns(2)
    with a:
        antes=int((validos['Dias para pagar']<5).sum())
        exibir_card_visual('Recuperações antes do D+5',_pct(antes,len(validos)),'verde')
        if len(validos): st.progress(antes/len(validos))
        st.caption(f'{antes} de {len(validos)} recuperações com data válida. {excluidos} excluídas. Referência: entrada em Pagou.')
    with b:
        exibir_card_visual('Clientes reincidentes',_pct(perfil['reincidentes'],perfil['total']),'amarelo')
        if perfil['total']: st.progress(perfil['reincidentes']/perfil['total'])
        st.caption(f"{perfil['reincidentes']} de {perfil['total']} clientes identificados; 6 meses anteriores. {perfil['sem_id']} card(s) sem Account ID.")
        if not perfil['cobertura']: st.warning('Histórico disponível não cobre toda a janela de reincidência.')
    st.divider()
    st.subheader('Desempenho semanal')
    semanal,sem_data=calcular_desempenho_semanal(cards,ref.month,ref.year,versao,hoje)
    if not semanal.empty:
        for col,rotulo,valor,cor in zip(st.columns(3),['Cards criados no período','Cards recuperados','Ticket recuperado'],[int(semanal['Entradas'].sum()),int(semanal['Recuperados'].sum()),formatar_reais(semanal['Valor recuperado'].sum())],['azul','verde','verde']):
            with col: exibir_card_visual(rotulo,valor,cor)
        _barras(semanal,'Semana',semanal['Semana'].tolist(),['Entradas','Recuperados'],['Entradas','Recuperações'],'Entradas x recuperações')
        st.caption('Por data de criação e última entrada em Pagou (cards atualmente pagos), incluindo vencimentos de meses anteriores. Semana em curso parcial. Ticket não equivale a caixa recebido.')
        if sem_data: st.caption(f'{sem_data} card(s) em Pagou sem data válida na base completa.')

    exibir_evolucao_pendencias(cards, ref.month, ref.year, versao, chave="dashboard")
