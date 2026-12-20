import csv
import io
import logging
import os
import time
from datetime import datetime, timedelta, time as hora
from zoneinfo import ZoneInfo

import streamlit as st
from documentos import validar, formatar, normalizar
from armazenamento import Banco, conferir_senha

st.set_page_config(page_title="Grupo Empresta – Cadastro", page_icon="📋", layout="centered")
BR = ZoneInfo("America/Sao_Paulo")
MENSAGEM = "Infelizmente, não conseguimos prosseguir com esse CPF/CNPJ."

def config(nome):
    if nome in os.environ:
        return os.environ[nome]
    return st.secrets[nome]

st.markdown("""
<style>
.block-container {max-width: 760px; padding-top: 3.5rem; padding-bottom: 3rem;}
[data-testid="stHeader"] {background: transparent;}
[data-testid="stForm"] {border-radius: 20px; padding: 1.5rem; border: 1px solid #dbe3e8;}
h1 {letter-spacing: -0.035em;}
.empresta-brand {
    display:flex; align-items:center; gap:13px; margin:0 0 1.6rem;
    color:#112c40;
}
.empresta-brandmark {
    width:54px; height:54px; border-radius:15px; background:#123b4a;
    display:flex; flex-direction:column; justify-content:center; gap:5px;
    padding:12px; flex-shrink:0; box-shadow:0 6px 16px rgba(18,59,74,.14);
}
.empresta-brandmark span {
    height:5px; border-radius:6px; background:#f7fbfa; display:block;
}
.empresta-brandmark span:nth-child(1) {width:100%;}
.empresta-brandmark span:nth-child(2) {width:72%; background:#66dfba;}
.empresta-brandmark span:nth-child(3) {width:48%;}
.empresta-brandname {display:flex; flex-direction:column; line-height:1.02;}
.empresta-grupo {font-size:14px; font-weight:650; letter-spacing:0.16em; color:#426073; text-transform:uppercase;}
.empresta-nome {font-size:36px; font-weight:750; letter-spacing:-.055em; color:#123b4a;}
.empresta-result {
    background:#ffffff; border:1px solid #dce6eb; border-radius:20px;
    padding:36px 26px 32px; text-align:center; margin:0 0 12px;
    box-shadow:0 8px 30px rgba(17,44,64,.07);
    color:#173949;
}
.empresta-result-icon {
    width:58px; height:58px; display:flex; align-items:center; justify-content:center;
    margin:0 auto 20px; border-radius:50%; background:#e8f0f4;
    color:#426779; font-size:28px; font-weight:600; font-family:Arial,sans-serif;
}
.empresta-result-message {
    font-size:clamp(18px, 2.8vw, 22px); font-weight:600;
    line-height:1.45; max-width:520px; margin:0 auto 14px; color:#173949;
}
.empresta-result-detail {
    font-size:14px; line-height:1.65; color:#4b6572; max-width:470px; margin:0 auto;
}
div[data-testid="stFormSubmitButton"] button[kind="primary"] {
    background:#123b4a; border-color:#123b4a; color:#fff;
}
div[data-testid="stFormSubmitButton"] button[kind="primary"]:hover {
    background:#1c5867; border-color:#1c5867;
}
@media (max-width: 480px) {
    .empresta-nome {font-size:30px;}
    .empresta-brandmark {width:48px;height:48px;}
    .empresta-result {padding:28px 17px;}
}
div[data-testid="stFormSubmitButton"] button {min-height: 3.15rem; border-radius: 10px; font-weight: 650;}
</style>
""", unsafe_allow_html=True)

def erro_servico():
    logging.error("Falha ao operar a base de cadastros.")
    st.error("Serviço temporariamente indisponível. Tente novamente mais tarde.")

try:
    responsavel = str(config("RESPONSAVEL")).strip()
    contato = str(config("CONTATO_PRIVACIDADE")).strip()
    dias = int(config("RETENCAO_DIAS"))
    banco = Banco(config("DATABASE_URL"), config("CHAVE_CRIPTOGRAFIA"), dias)
    if not responsavel or not contato:
        raise ValueError("Configuração incompleta")
except Exception:
    erro_servico()
    st.stop()

AVISO_CURTO = (f"{responsavel} armazena nome/razão social e CPF/CNPJ para registro de interesse e consulta interna. "
               "Não há análise de crédito nem consulta a bases externas, e não há continuidade por este canal.")
AVISO_DETALHES = (f"Prazo de retenção: {dias} dias. A limpeza ocorre no próximo cadastro ou acesso administrativo após o vencimento. "
                  f"Informações ou exclusão: {contato}.")
AVISO = AVISO_CURTO + " " + AVISO_DETALHES

def mostrar_logo():
    # Identidade visual original, incorporada na página (sem arquivo externo).
    st.markdown("""
    <div class="empresta-brand" role="img" aria-label="Grupo Empresta">
        <div class="empresta-brandmark" aria-hidden="true"><span></span><span></span><span></span></div>
        <div class="empresta-brandname"><span class="empresta-grupo">Grupo</span><span class="empresta-nome">Empresta</span></div>
    </div>
    """, unsafe_allow_html=True)


def publico():
    mostrar_logo()
    st.title("Cadastro de CPF/CNPJ")
    st.write("Informe seus dados para registrar seu interesse.")
    with st.form("formulario", clear_on_submit=False):
        documento = st.text_input("CPF ou CNPJ", placeholder="Digite seu CPF ou CNPJ", max_chars=32, help="Informe apenas um documento.")
        nome = st.text_input("Nome completo / Razão social *", placeholder="Digite seu nome completo ou razão social", max_chars=250)
        st.caption(AVISO_CURTO)
        with st.expander("Privacidade e retenção"):
            st.write(AVISO_DETALHES)
        autorizado = st.checkbox("Autorizo o armazenamento do meu nome/razão social e CPF/CNPJ para a finalidade informada.")
        enviar = st.form_submit_button("Enviar cadastro", type="primary", use_container_width=True)
    if enviar:
        nome = " ".join(nome.split())
        if not nome or not any(c.isalpha() for c in nome):
            st.warning("Preencha o campo Nome completo / Razão social.")
            return
        if not autorizado:
            st.warning("É necessário autorizar o armazenamento antes de enviar.")
            return
        try:
            tipo, doc = validar(documento)
        except ValueError as erro:
            st.warning(str(erro))
            return
        try:
            banco.preparar()
            banco.inserir(tipo, doc, AVISO, nome)
        except Exception:
            erro_servico()
            return
        st.session_state["cadastro_enviado"] = True
        st.rerun()

def admin():
    st.caption(responsavel)
    st.title("Área administrativa")
    agora = time.time()
    if st.session_state.get("aberta_ate", 0) <= agora:
        st.session_state.pop("aberta_ate", None)
        st.write("Acesso reservado ao responsável pelos cadastros.")
        if st.session_state.get("aguardar_ate", 0) > agora:
            st.warning("Aguarde alguns instantes antes de tentar novamente.")
            return
        with st.form("login"):
            senha = st.text_input("Senha administrativa", type="password", max_chars=256)
            entrar = st.form_submit_button("Entrar", type="primary", use_container_width=True)
        if entrar:
            try:
                correta = conferir_senha(senha, config("ADMIN_PASSWORD_HASH"))
            except Exception:
                erro_servico()
                return
            if correta:
                st.session_state["aberta_ate"] = agora + 900
                st.session_state["falhas"] = 0
                st.rerun()
            else:
                st.session_state["falhas"] = st.session_state.get("falhas", 0) + 1
                if st.session_state["falhas"] >= 5:
                    st.session_state["aguardar_ate"] = agora + 60
                    st.session_state["falhas"] = 0
                st.error("Senha incorreta.")
        return
    if st.button("Sair", type="secondary"):
        st.session_state.pop("aberta_ate", None)
        st.rerun()
    st.subheader("Registros recebidos")
    hoje = datetime.now(BR).date()
    a, b = st.columns(2)
    inicio = a.date_input("Data inicial", hoje - timedelta(days=30), format="DD/MM/YYYY")
    fim = b.date_input("Data final", hoje, format="DD/MM/YYYY")
    tipo = st.selectbox("Tipo de documento", ["Todos", "CPF", "CNPJ"])
    busca = st.text_input("Pesquisar CPF/CNPJ", placeholder="Documento completo ou parte dele", max_chars=32)
    busca_nome = st.text_input("Pesquisar nome / razão social", placeholder="Nome completo ou parte dele", max_chars=250)
    if inicio > fim:
        st.warning("A data inicial não pode ser posterior à final.")
        return
    try:
        banco.preparar()
        linhas = banco.listar(datetime.combine(inicio, hora.min, BR), datetime.combine(fim+timedelta(days=1), hora.min, BR), tipo)
    except Exception:
        erro_servico()
        return
    termo = normalizar(busca)
    if termo:
        linhas = [l for l in linhas if termo in l[2]]
    termo_nome = busca_nome.strip().casefold()
    if termo_nome:
        linhas = [l for l in linhas if termo_nome in (l[4] or "").casefold()]
    st.metric("Cadastros encontrados", len(linhas))
    registros = [{"ID": i, "TIPO": t, "CPF/CNPJ": formatar(d), "NOME / RAZÃO SOCIAL": n or "Não informado",
                 "DATA": dt.astimezone(BR).strftime("%d/%m/%Y"), "HORA": dt.astimezone(BR).strftime("%H:%M:%S")} for i,t,d,dt,n in linhas]
    if not registros:
        st.info("Nenhum cadastro encontrado.")
        return
    st.dataframe(registros, hide_index=True, use_container_width=True)
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=["ID", "TIPO", "CPF/CNPJ", "NOME / RAZÃO SOCIAL", "DATA", "HORA"], delimiter=";")
    writer.writeheader()
    # Protege contra fórmulas em nomes inseridos por visitantes no CSV.
    for registro in registros:
        linha_csv = dict(registro)
        nome_csv = linha_csv["NOME / RAZÃO SOCIAL"]
        if nome_csv.lstrip().startswith(("=", "+", "-", "@")):
            linha_csv["NOME / RAZÃO SOCIAL"] = "'" + nome_csv
        writer.writerow(linha_csv)
    st.download_button("Exportar registros em CSV", buffer.getvalue().encode("utf-8-sig"), "cadastros.csv", "text/csv")
    st.caption("O CSV contém nomes e documentos completos. Armazene-o somente em local protegido.")
    with st.expander("Excluir registro"):
        ids = [r["ID"] for r in registros]
        id_alvo = st.selectbox("ID do registro", ids)
        confirmar = st.checkbox("Confirmo a exclusão definitiva deste registro.")
        if st.button("Excluir registro", disabled=not confirmar):
            try:
                banco.excluir(id_alvo)
                st.rerun()
            except Exception:
                erro_servico()

if st.query_params.get("admin") == "1":
    admin()
elif st.session_state.get("cadastro_enviado"):
    mostrar_logo()
    st.title("Análise Concluída")
    st.markdown(f"""
    <div class="empresta-result" role="status">
        <div class="empresta-result-icon" aria-hidden="true">i</div>
        <p class="empresta-result-message">{MENSAGEM}</p>
        <p class="empresta-result-detail">A validação do formato do documento foi concluída.</p>
    </div>
    """, unsafe_allow_html=True)
    if st.button("Voltar", use_container_width=True):
        st.session_state.pop("cadastro_enviado", None)
        st.rerun()
else:
    publico()
