import streamlit as st
import psycopg
from psycopg.rows import dict_row
from decimal import Decimal, ROUND_HALF_UP
from datetime import date, timedelta, datetime
from zoneinfo import ZoneInfo
from dateutil.relativedelta import relativedelta
from num2words import num2words
from io import BytesIO
from zipfile import ZipFile
from lxml import etree
from docx import Document
import pandas as pd
import secrets, hmac, os
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, KeepTogether, LongTable
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfbase.pdfmetrics import stringWidth
from xml.sax.saxutils import escape
from pathlib import Path
st.set_page_config(page_title='Sistema de Empréstimos',page_icon='📊',layout='wide')
st.markdown("""<style>
.stApp {background:#f3f6fa;color:#172b45;}
[data-testid="stSidebar"] {background:#142b49;}
[data-testid="stSidebar"] h1,[data-testid="stSidebar"] h2,[data-testid="stSidebar"] h3,[data-testid="stSidebar"] label,[data-testid="stSidebar"] p {color:#f1f5fa;}
[data-testid="stSidebar"] [role="radiogroup"] {gap:12px;}
[data-testid="stMetric"] {background:white;border:1px solid #dce5ef;border-radius:14px;padding:18px;box-shadow:0 3px 12px #142b490b;}
[data-testid="stMetricValue"] {color:#174b78;font-size:1.8rem;}
.stButton button,.stDownloadButton button,.stFormSubmitButton button {background:#174b78;color:white;border:0;border-radius:8px;font-weight:600;}
.stButton button:hover,.stDownloadButton button:hover,.stFormSubmitButton button:hover {background:#23649b;color:white;}
[data-testid="stForm"] {background:white;border-radius:14px;padding:24px;}
h1,h2,h3 {color:#142b49;letter-spacing:-.025em;}
.stApp label,.stApp h1,.stApp h2,.stApp h3,.stApp p,.stApp button,.stApp [role="option"],.stApp [data-baseweb="select"],.stApp textarea,.stApp input:not([type="password"]):not([aria-label="E-mail"]) {text-transform:uppercase;}
[data-testid="stSidebar"] .stButton button {width:100%;text-align:left;justify-content:flex-start;background:#25466a;border:1px solid #426181;padding:12px 16px;}
[data-testid="stSidebar"] .stButton button[kind="primary"] {background:#347bb0;}
.block-container {padding-top:3rem;max-width:1440px;}

/* O aviso de limite tem som, mas nao deve ocupar espaco com um player. */
.st-key-aviso_limite_emprestimo [data-testid="stElementContainer"]:has(audio),
.st-key-aviso_limite_emprestimo .element-container:has(audio),
.st-key-aviso_limite_emprestimo [data-testid="stAudio"],
.st-key-aviso_limite_emprestimo audio {
    display:none !important;
}


/* Overlay follows Streamlit's own running-state indicator. */
@keyframes loading-hourglass {0%,35% {transform:rotate(0deg);} 65%,100% {transform:rotate(180deg);}}
body:has([data-testid="stStatusWidget"] [data-testid="stStatusWidgetRunningIcon"])::before,
body:has([data-testid="stAppViewContainer"][data-test-script-state="running"])::before {
 content:"";position:fixed;inset:0;background:rgba(20,43,73,.28);z-index:99990;pointer-events:auto;
}
body:has([data-testid="stStatusWidget"] [data-testid="stStatusWidgetRunningIcon"])::after,
body:has([data-testid="stAppViewContainer"][data-test-script-state="running"])::after {
 content:"CARREGANDO...";position:fixed;top:50%;left:50%;transform:translate(-50%,-50%);z-index:99991;background:white;color:#142b49;border-radius:18px;padding:88px 48px 30px;box-shadow:0 12px 50px #142b4940;font:700 20px sans-serif;pointer-events:none;
}
#capptar-loading-hourglass {display:none;}
body:has([data-testid="stStatusWidget"] [data-testid="stStatusWidgetRunningIcon"]) #capptar-loading-hourglass,
body:has([data-testid="stAppViewContainer"][data-test-script-state="running"]) #capptar-loading-hourglass {
 display:block;position:fixed;top:calc(50% - 48px);left:calc(50% - 20px);width:40px;height:40px;z-index:99992;color:#347bb0;font-size:32px;line-height:40px;text-align:center;animation:loading-hourglass 1.6s infinite;pointer-events:none;
}
</style><div id="capptar-loading-hourglass" aria-hidden="true">⌛</div>""",unsafe_allow_html=True)
def today_br():
    return datetime.now(ZoneInfo('America/Sao_Paulo')).date()
def config(k):
    if os.environ.get(k): return os.environ[k]
    try: return st.secrets.get(k, '')
    except (FileNotFoundError, KeyError): return ''
def db():
    return psycopg.connect(config('DATABASE_URL'),row_factory=dict_row,sslmode='require',connect_timeout=15,prepare_threshold=None)
def query(sql,args=()):
    with st.spinner("⌛ CARREGANDO..."):
        with db() as c:
            cur=c.execute(sql,args)
            return cur.fetchall() if cur.description else []
def money(x): return f'{x:,.2f}'.replace(',','X').replace('.',',').replace('X','.')
def ext(x): return num2words(x,lang='pt_BR',to='currency')
def dec(x): return Decimal(str(x)).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
def schedule(p,r,n,method,first,freq):
    p=dec(p); r=Decimal(str(r))/100; balance=p; rows=[]
    fixed=dec(p*r/(1-(1+r)**(-n))) if r and method=='Price' else dec(p/n)
    for i in range(n):
        interest=dec((p if method=='Simples' else balance)*r)
        capital=balance if i==n-1 else (min(balance,max(Decimal(0),fixed-interest)) if method=='Price' and r else min(balance,dec(p/n)))
        balance-=capital
        due=first+relativedelta(months=i) if freq=='Mensal' else first+timedelta(days=i*{'Diária':1,'Semanal':7,'Quinzenal':15}[freq])
        rows.append((i+1,due,capital,interest))
    return rows
if not config('ADMIN_PASSWORD') or not config('DATABASE_URL'):
    st.error('Configure DATABASE_URL e ADMIN_PASSWORD nos secrets.'); st.stop()
if not st.session_state.get('auth'):
    st.title('Sistema | Acesso restrito')
    with st.form('login'):
        user=st.text_input('Usuário'); password=st.text_input('Senha',type='password')
        if st.form_submit_button('Entrar'):
            if user=='admin' and hmac.compare_digest(password,config('ADMIN_PASSWORD')): st.session_state.auth=True; st.rerun()
            else: st.error('Credenciais inválidas')
    st.stop()
query('''CREATE TABLE IF NOT EXISTS people(id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, kind text NOT NULL, name text NOT NULL, tax text NOT NULL, rg text NOT NULL, address text NOT NULL, phone text, email text, city text NOT NULL, qualification text NOT NULL);
CREATE TABLE IF NOT EXISTS loans(id integer PRIMARY KEY, client bigint REFERENCES people(id), creditor bigint REFERENCES people(id), principal numeric(18,2), rate numeric, method text, frequency text, issued date, notes text, penalty numeric, mora numeric);
CREATE TABLE IF NOT EXISTS installments(id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, loan integer REFERENCES loans(id), number integer, due date, capital numeric(18,2), interest numeric(18,2), UNIQUE(loan,number));
CREATE TABLE IF NOT EXISTS payments(id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, installment bigint REFERENCES installments(id), paid date, amount numeric(18,2), charges numeric(18,2), discount numeric(18,2), memo text, reversed boolean DEFAULT false);''')
query('''ALTER TABLE people ADD COLUMN IF NOT EXISTS credit_limit numeric(18,2), ADD COLUMN IF NOT EXISTS income numeric(18,2), ADD COLUMN IF NOT EXISTS workplace text, ADD COLUMN IF NOT EXISTS guarantee text;''')
query("""CREATE TABLE IF NOT EXISTS client_attachments(id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, person bigint NOT NULL REFERENCES people(id), category text NOT NULL, filename text NOT NULL, mime text NOT NULL, content bytea NOT NULL);""")
# Persistent six-digit codes; migration is transactional and serialized.
with db() as conn:
    conn.execute("SELECT pg_advisory_xact_lock(270601)")
    conn.execute("ALTER TABLE people ADD COLUMN IF NOT EXISTS client_code integer")
    conn.execute("CREATE SEQUENCE IF NOT EXISTS client_code_seq MINVALUE 100000 MAXVALUE 999999 START 100000 NO CYCLE")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS people_client_code_unique ON people(client_code)")
    conn.execute("UPDATE people SET client_code=nextval('client_code_seq') WHERE kind='cliente' AND client_code IS NULL")

query("""CREATE TABLE IF NOT EXISTS signature_requests(loan integer PRIMARY KEY REFERENCES loans(id), state text NOT NULL, remote_id text, details jsonb, created_at timestamptz DEFAULT now());""")

# Additive schema shared by WEB and CLASSIC. Existing rows are unchanged.
RENEG_SCHEMA = """
CREATE TABLE IF NOT EXISTS renegotiations(
    new_loan integer PRIMARY KEY REFERENCES loans(id),
    source_loan integer NOT NULL REFERENCES loans(id),
    state text NOT NULL DEFAULT 'PENDENTE' CHECK(state IN ('PENDENTE','ATIVADA','REVISAR','CANCELADA')),
    original_balance numeric(18,2) NOT NULL CHECK(original_balance>0),
    agreed_total numeric(18,2) NOT NULL CHECK(agreed_total>0),
    source_snapshot jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    activated_at timestamptz, confirmed_remote_id text, review_reason text,
    CHECK(new_loan<>source_loan)
);
CREATE UNIQUE INDEX IF NOT EXISTS renegotiations_source_open_idx
ON renegotiations(source_loan) WHERE state<>'CANCELADA';
CREATE OR REPLACE FUNCTION ontera_guard_renegotiation_payments()
RETURNS trigger LANGUAGE plpgsql AS $guard$
DECLARE installment_id bigint;
        loan_id integer;
BEGIN
    IF TG_OP='UPDATE' AND OLD.installment IS DISTINCT FROM NEW.installment THEN
        RAISE EXCEPTION 'Nao e permitido alterar a parcela de um pagamento';
    END IF;
    IF TG_OP='DELETE' THEN installment_id:=OLD.installment;
    ELSE installment_id:=NEW.installment; END IF;
    SELECT loan INTO loan_id FROM installments WHERE id=installment_id FOR UPDATE;
    IF EXISTS (SELECT 1 FROM renegotiations r WHERE
          (r.source_loan=loan_id AND r.state='ATIVADA') OR
          (r.new_loan=loan_id AND r.state<>'ATIVADA')) THEN
        RAISE EXCEPTION 'Parcela bloqueada por renegociacao: atualize ONTERA e consulte o acordo';
    END IF;
    IF TG_OP='DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$guard$;
DROP TRIGGER IF EXISTS ontera_guard_renegotiation_payments ON payments;
CREATE TRIGGER ontera_guard_renegotiation_payments
BEFORE INSERT OR UPDATE OR DELETE ON payments FOR EACH ROW
EXECUTE FUNCTION ontera_guard_renegotiation_payments();
"""
if not st.session_state.get('_reneg_schema_ready'):
    try:
        with db() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(270603)")
            conn.execute(RENEG_SCHEMA)
        st.session_state['_reneg_schema_ready']=True
    except psycopg.Error:
        st.error('NÃO FOI POSSÍVEL INICIALIZAR O MÓDULO DE RENEGOCIAÇÃO. CONFIRA AS PERMISSÕES DO BANCO; NENHUMA ALTERAÇÃO FOI CONFIRMADA.')
        st.stop()

def validar_cpf_getbyte(valor):
    """Validação local antes de qualquer requisição que possa ser cobrada."""
    import re
    raw=(valor or '').strip()
    if not re.fullmatch(r'(?:[0-9]{11}|[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2})',raw):
        raise ValueError('INFORME UM CPF COM 11 DÍGITOS, COM OU SEM PONTUAÇÃO.')
    cpf=re.sub(r'[^0-9]','',raw)
    if len(set(cpf))==1:
        raise ValueError('CPF INVÁLIDO. CONFIRA OS DÍGITOS.')
    def check_digit(n):
        resto=sum(int(cpf[i])*(n+1-i) for i in range(n))*10%11
        return 0 if resto==10 else resto
    if check_digit(9)!=int(cpf[9]) or check_digit(10)!=int(cpf[10]):
        raise ValueError('CPF INVÁLIDO. CONFIRA OS DÍGITOS.')
    return cpf

def consultar_getbyte_nome(cpf):
    """Consulta básica oficial da getByte. Retém somente o nome solicitado."""
    import requests
    digits=validar_cpf_getbyte(cpf)
    key=str(config('GETBYTE_API_KEY') or '').strip()
    if not key:
        raise ValueError('CONSULTA CPF NÃO CONFIGURADA. INFORME O NOME MANUALMENTE.')
    try:
        response=requests.post(
            'https://gateway.getbyte.co/api/v1/cpf/basico',
            headers={'Authorization':'Bearer '+key,'Accept':'application/json',
                     'Content-Type':'application/json','User-Agent':'ONTERA/3.6.13'},
            json={'cpf':digits},timeout=(5,20),allow_redirects=False)
    except requests.RequestException:
        # Não repetir automaticamente: uma falha de transporte pode ocorrer depois da cobrança.
        raise ValueError('NÃO FOI POSSÍVEL CONFIRMAR A CONSULTA. VERIFIQUE O CONSUMO NO PAINEL GETBYTE ANTES DE TENTAR NOVAMENTE, OU INFORME O NOME MANUALMENTE.') from None
    status=response.status_code
    if status in (401,403):
        raise ValueError('ACESSO GETBYTE NÃO AUTORIZADO. CONFIRA A CHAVE E AS PERMISSÕES.')
    if status==402:
        raise ValueError('SALDO GETBYTE INSUFICIENTE. RECARREGUE A CARTEIRA OU INFORME O NOME MANUALMENTE.')
    if status==400:
        raise ValueError('CPF OU SOLICITAÇÃO RECUSADA PELA GETBYTE. CONFIRA OS DADOS.')
    if status==404:
        raise ValueError('CPF NÃO ENCONTRADO NA GETBYTE. INFORME O NOME MANUALMENTE.')
    if status==429:
        raise ValueError('LIMITE DE CONSULTAS GETBYTE ATINGIDO. TENTE MAIS TARDE.')
    if status==503:
        raise ValueError('SERVIÇO GETBYTE TEMPORARIAMENTE INDISPONÍVEL. TENTE MAIS TARDE OU INFORME O NOME MANUALMENTE.')
    if status!=200:
        raise ValueError('A GETBYTE NÃO CONFIRMOU A CONSULTA. CONFIRA O CONSUMO ANTES DE TENTAR NOVAMENTE.')
    try:
        payload=response.json()
        data=payload.get('data') if isinstance(payload,dict) else None
        if not isinstance(data,dict):
            raise ValueError()
        returned_cpf=validar_cpf_getbyte(str(data.get('cpf') or ''))
        nome=data.get('nome')
        if returned_cpf!=digits or not isinstance(nome,str) or not nome.strip():
            raise ValueError()
        return ' '.join(nome.split()).upper()
    except (ValueError,TypeError):
        raise ValueError('A GETBYTE NÃO RETORNOU UM NOME CONFIRMADO PARA ESSE CPF. INFORME O NOME MANUALMENTE.') from None

def limpar_nome_automatico_cpf(prefix):
    state=st.session_state
    state.pop(prefix+'_cpf_status',None)
    anterior=state.get(prefix+'_cpf_result') or {}
    try: atual=validar_cpf_getbyte(state.get(prefix+'_tax',''))
    except ValueError: atual=None
    if anterior and (atual!=anterior.get('cpf') or state.get(prefix+'_qual','pessoa física')!='pessoa física'):
        # Não apaga um nome que o operador editou manualmente.
        if state.get(prefix+'_name')==anterior.get('nome'):
            state[prefix+'_name']=''

def preencher_nome_getbyte(prefix):
    """Disparado exclusivamente pelo botão: não consulta em cada rerun da página."""
    state=st.session_state
    status_key=prefix+'_cpf_status'
    if state.get(prefix+'_qual','pessoa física')!='pessoa física':
        state[status_key]=('warning','CONSULTA DISPONÍVEL SOMENTE PARA PESSOA FÍSICA.')
        return
    try:
        cpf=validar_cpf_getbyte(state.get(prefix+'_tax',''))
        anterior=state.get(prefix+'_cpf_result') or {}
        if anterior.get('cpf')==cpf and anterior.get('nome'):
            nome=anterior['nome']
            status='NOME PREENCHIDO COM O RESULTADO DESTE CADASTRO. SEM NOVA CONSULTA.'
        else:
            nome=consultar_getbyte_nome(cpf)
            state[prefix+'_cpf_result']={'cpf':cpf,'nome':nome}
            status='NOME LOCALIZADO COM SUCESSO. CONFIRA OS DADOS ANTES DE CADASTRAR.'
        state[prefix+'_name']=nome
        state[status_key]=('success',status)
    except ValueError as exc:
        state[status_key]=('warning',str(exc))

def limpar_metadados_cadastro_cliente():
    # A consulta é restrita ao rascunho; não armazenamos o retorno em cache global.
    prefix='new_client_'+str(st.session_state.get('person_revision',0))
    for suffix in ('_cpf_result','_cpf_status','_cep_status','_cep_auto','_cep_confirmado'):
        st.session_state.pop(prefix+suffix,None)

def cep_digits(cep):
    import re
    raw=(cep or '').strip()
    if not raw:
        return ''
    if not re.fullmatch(r'[0-9]{5}-?[0-9]{3}',raw):
        raise ValueError('INFORME UM CEP COM 8 DÍGITOS.')
    return raw.replace('-','')

def buscar_endereco_cep(cep):
    """Envia exclusivamente o CEP ao ViaCEP; sem dados pessoais do cadastro."""
    import json
    from urllib.request import Request, urlopen
    from urllib.error import URLError
    digits=cep_digits(cep)
    if not digits:
        raise ValueError('INFORME O CEP.')
    try:
        req=Request(f'https://viacep.com.br/ws/{digits}/json/',
                    headers={'User-Agent':'ONTERA/3.6.13','Accept':'application/json'})
        with urlopen(req,timeout=7) as response:
            payload=json.loads(response.read(65536))
        if not isinstance(payload,dict):
            raise ValueError('RESPOSTA DO CEP INVÁLIDA.')
    except (URLError,OSError,ValueError):
        raise ValueError('NÃO FOI POSSÍVEL CONSULTAR O CEP AGORA. PREENCHA MANUALMENTE OU TENTE NOVAMENTE.') from None
    if payload.get('erro') is True or str(payload.get('erro','')).lower()=='true':
        raise ValueError('CEP NÃO ENCONTRADO. CONFIRA O NÚMERO OU PREENCHA MANUALMENTE.')
    result={field:str(payload.get(api_field) or '').strip().upper()
            for field,api_field in [('logradouro','logradouro'),('bairro','bairro'),('cidade','localidade'),('uf','uf')]}
    if not result['cidade'] or not result['uf']:
        raise ValueError('O SERVIÇO NÃO RETORNOU A CIDADE/UF. PREENCHA MANUALMENTE OU TENTE NOVAMENTE.')
    return result

def atualizar_endereco_cep(prefix):
    """Callback fora de st.form: consulta ao concluir o campo ou clicar em consultar."""
    state=st.session_state
    status_key=prefix+'_cep_status'
    cep_key=prefix+'_cep'
    last_key=prefix+'_cep_auto'
    previous=state.get(last_key,{})
    previous_cep=state.get(prefix+'_cep_confirmado')
    raw=state.get(cep_key,'')
    try:
        digits=cep_digits(raw)
    except ValueError as exc:
        state[status_key]=('warning',str(exc))
        digits=None
    if digits is not None and digits:
        state[cep_key]=digits[:5]+'-'+digits[5:]
        try:
            result=buscar_endereco_cep(digits)
        except ValueError as exc:
            state[status_key]=('warning',str(exc))
        else:
            # Atualiza dados retornados, não apaga campos manuais ausentes no novo CEP.
            for field,value in result.items():
                key=prefix+'_'+field
                if value:
                    state[key]=value
                elif previous.get(field) and state.get(key)==previous[field]:
                    state[key]=''
            state[last_key]={field:value for field,value in result.items() if value}
            state[prefix+'_cep_confirmado']=digits
            if not result['logradouro'] or not result['bairro']:
                state[status_key]=('info','CEP LOCALIZADO. COMPLETE OS CAMPOS DE ENDEREÇO QUE ESTIVEREM EM BRANCO.')
            else:
                state[status_key]=('success','ENDEREÇO LOCALIZADO. INFORME O NÚMERO E O COMPLEMENTO, SE HOUVER.')
            return
    elif digits=='':
        state.pop(status_key,None)
    # Se a consulta falhar, não deixe rua/cidade automáticas de um CEP anterior
    # parecerem confirmadas para o novo CEP. Dados manuais e número/complemento são preservados.
    if digits and digits==previous_cep:
        return
    for field,value in previous.items():
        key=prefix+'_'+field
        if value and state.get(key)==value:
            state[key]=''
    state.pop(last_key,None)
    state.pop(prefix+'_cep_confirmado',None)

def montar_endereco_cliente(cep,logradouro,numero,complemento,bairro,cidade,uf):
    digits=cep_digits(cep)
    # O contrato e os outros aplicativos continuam lendo os campos address e city.
    cidade_uf=cidade.strip().upper()
    if cidade_uf and uf.strip():
        cidade_uf+='/'+uf.strip().upper()
    if not logradouro.strip():
        return '',cidade_uf
    partes=[str(x).strip().upper() for x in (logradouro,numero,complemento,bairro,cidade_uf) if str(x).strip()]
    endereco=', '.join(partes)
    if digits:
        endereco+=' - CEP '+digits[:5]+'-'+digits[5:]
    return endereco,cidade_uf

def campos_endereco_novo_cliente(prefix):
    st.subheader('Endereço')
    cep_col,btn_col=st.columns([3,1],vertical_alignment='bottom')
    cep=cep_col.text_input('CEP',key=prefix+'_cep',placeholder='00000-000',max_chars=9,
                          on_change=atualizar_endereco_cep,args=(prefix,),
                          help='AO CONCLUIR O CEP, PRESSIONE ENTER OU SAIA DO CAMPO PARA BUSCAR O ENDEREÇO.')
    btn_col.button('CONSULTAR CEP',key=prefix+'_cep_consultar',on_click=atualizar_endereco_cep,args=(prefix,))
    aviso=st.session_state.get(prefix+'_cep_status')
    if aviso:
        getattr(st,aviso[0])(aviso[1])
    rua=st.text_input('Logradouro',key=prefix+'_logradouro',placeholder='RUA / AVENIDA')
    a,b=st.columns(2)
    numero=a.text_input('Número',key=prefix+'_numero',placeholder='NÚMERO OU S/N')
    complemento=b.text_input('Complemento',key=prefix+'_complemento')
    a,b,c=st.columns([2,2,1])
    bairro=a.text_input('Bairro',key=prefix+'_bairro')
    cidade=b.text_input('Cidade',key=prefix+'_cidade')
    uf=c.text_input('UF',key=prefix+'_uf',max_chars=2)
    return cep,rua,numero,complemento,bairro,cidade,uf

ANALYSIS_ATTACHMENT_CATEGORY='RELATÓRIO DE ANÁLISE'

def attachment_inputs(key):
    docs=st.file_uploader('ANEXAR DOCUMENTOS',type=['pdf','png','jpg','jpeg'],accept_multiple_files=True,key=key+'_docs')
    photo=st.file_uploader('ANEXAR SELFIE',type=['png','jpg','jpeg'],key=key+'_photo')
    reports=st.file_uploader('ANEXAR RELATÓRIO DE ANÁLISE (PDF)',type=['pdf'],accept_multiple_files=True,
                            key=key+'_analysis_pdf',help='RELATÓRIOS VINCULADOS EXCLUSIVAMENTE A ESTE CLIENTE. ATÉ 10 MB POR PDF.')
    return ([('DOCUMENTO',f) for f in docs]+[('SELFIE',f) for f in [photo] if f is not None]
            +[(ANALYSIS_ATTACHMENT_CATEGORY,f) for f in reports])

def validate_files(files):
    from PIL import Image
    for category,f in files:
        raw=f.getvalue()
        if not raw or len(raw)>10*1024*1024: raise ValueError('ARQUIVO VAZIO OU SUPERIOR A 10 MB.')
        if category==ANALYSIS_ATTACHMENT_CATEGORY:
            # PDF do relatório não pode ser uma imagem apenas renomeada.
            from pypdf import PdfReader
            from pathlib import PurePath
            if PurePath(str(f.name)).suffix.lower()!='.pdf' or not raw.startswith(b'%PDF-'):
                raise ValueError('RELATÓRIO DE ANÁLISE: ENVIE UM PDF VÁLIDO.')
            try:
                reader=PdfReader(BytesIO(raw),strict=False)
                if not reader.is_encrypted and len(reader.pages)<1:
                    raise ValueError()
            except Exception:
                raise ValueError('RELATÓRIO DE ANÁLISE: PDF INVÁLIDO OU CORROMPIDO.') from None
            continue
        if f.type=='application/pdf' and category=='DOCUMENTO' and raw.startswith(b'%PDF-'): continue
        try:
            with Image.open(BytesIO(raw)) as im:
                if im.format not in ('JPEG','PNG'): raise ValueError()
                im.verify()
        except Exception: raise ValueError('IMAGEM INVÁLIDA.')

def save_files(conn,person,files):
    for category,f in files:
        mime='application/pdf' if category==ANALYSIS_ATTACHMENT_CATEGORY else f.type
        filename=Path(str(f.name).replace(chr(92),'/')).name
        conn.execute('INSERT INTO client_attachments(person,category,filename,mime,content) VALUES (%s,%s,%s,%s,%s)',(person,category,filename,mime,f.getvalue()))

def show_client_attachment(person_id,att):
    if st.checkbox(att['category']+' — '+att['filename'],key='att_'+str(att['id'])):
        found=query('SELECT content FROM client_attachments WHERE id=%s AND person=%s',(att['id'],person_id))
        if not found:
            st.warning('ANEXO NÃO ENCONTRADO. ATUALIZE A PÁGINA.')
            return
        raw=bytes(found[0]['content'])
        if att['category']=='SELFIE': st.image(raw,width=220)
        st.download_button('BAIXAR RELATÓRIO PDF' if att['category']==ANALYSIS_ATTACHMENT_CATEGORY else 'BAIXAR ARQUIVO',
                           raw,att['filename'],mime=att['mime'],key='dlatt_'+str(att['id']))

def upper_frame(df):
    return df.rename(columns=lambda x:str(x).upper()).map(lambda x:x.upper() if isinstance(x,str) else x.strftime('%d/%m/%Y') if isinstance(x,date) else x)
VIEW='''SELECT i.*, p.name AS cliente, c.name AS credor, COALESCE(s.paid,0) AS pago, COALESCE(s.charges,0) AS encargos, COALESCE(s.discount,0) AS desconto, i.capital+i.interest-COALESCE(s.paid,0)+COALESCE(s.charges,0)-COALESCE(s.discount,0) AS saldo_original, CASE WHEN old.new_loan IS NOT NULL AND (i.capital+i.interest-COALESCE(s.paid,0)+COALESCE(s.charges,0)-COALESCE(s.discount,0))>0 THEN 0 ELSE i.capital+i.interest-COALESCE(s.paid,0)+COALESCE(s.charges,0)-COALESCE(s.discount,0) END AS saldo, (old.new_loan IS NOT NULL AND (i.capital+i.interest-COALESCE(s.paid,0)+COALESCE(s.charges,0)-COALESCE(s.discount,0))>0) AS renegotiated, (rn.new_loan IS NOT NULL) AS is_agreement FROM installments i JOIN loans l ON l.id=i.loan AND NOT EXISTS (SELECT 1 FROM renegotiations pending WHERE pending.new_loan=l.id AND pending.state<>'ATIVADA') LEFT JOIN renegotiations rn ON rn.new_loan=l.id LEFT JOIN renegotiations old ON old.source_loan=l.id AND old.state='ATIVADA' JOIN people p ON p.id=l.client JOIN people c ON c.id=l.creditor LEFT JOIN (SELECT installment,SUM(amount) paid,SUM(charges) charges,SUM(discount) discount FROM payments WHERE NOT reversed GROUP BY installment) s ON s.installment=i.id'''
def rows(): return query(VIEW+' ORDER BY i.due,i.id')
def status(r): return 'Renegociada' if r.get('renegotiated') else 'Pago' if r['saldo']==0 else 'Vencido' if r['due']<today_br() else 'Parcial' if r['pago'] else 'Em aberto'
def filtrar_parcelas_relatorio(data, situacao, hoje, inicio=None, fim=None):
    # Período opcional e inclusivo, referente ao vencimento (não ao pagamento).
    # Uma única data preenchida limita apenas um lado do intervalo.
    if inicio is not None and fim is not None and inicio > fim:
        raise ValueError('A DATA INICIAL NÃO PODE SER POSTERIOR À DATA FINAL.')
    selecionadas = [
        x for x in data
        if (inicio is None or x['due'] >= inicio)
        and (fim is None or x['due'] <= fim)
    ]
    # A parcela somente está vencida quando ainda possui saldo e a data passou.
    # Vencimentos de hoje permanecem em "A vencer"; a baixa parcial mantém o saldo.
    if situacao == 'Vencidas':
        return [x for x in selecionadas if x['saldo'] > 0 and x['due'] < hoje]
    if situacao == 'A vencer':
        return [x for x in selecionadas if x['saldo'] > 0 and x['due'] >= hoje]
    # A baixa por renegociação zera o saldo sem registrar pagamento.
    if situacao == 'Pagas':
        return [x for x in selecionadas if x['saldo'] == 0 and not x.get('renegotiated')]
    if situacao == 'Renegociadas':
        return [x for x in selecionadas if x.get('renegotiated')]
    return selecionadas

def listar_todas_parcelas():
    # Executado como callback antes da próxima execução dos widgets.
    # A situação e o período escolhidos são mantidos; apenas o devedor é limpo.
    st.session_state['rel_devedor_cpf'] = ''
    st.session_state['rel_devedor_nome'] = ''

def excel(data):
    b=BytesIO(); pd.DataFrame(data).map(lambda v: ('\''+v) if isinstance(v,str) and v.startswith(('=','+','-','@')) else v).to_excel(b,index=False); return b.getvalue()
def relatorio_gerencial_pdf(report, registros, filtros, resumo=(), observacao=None):
    """Exporta os mesmos registros filtrados da tela, sem consultar ou mudar o banco."""
    out=BytesIO()
    page_size=landscape(A4)
    navy=colors.HexColor('#142B49')
    blue=colors.HexColor('#174B78')
    muted=colors.HexColor('#526478')
    border=colors.HexColor('#DCE5EF')
    doc=SimpleDocTemplate(out,pagesize=page_size,leftMargin=27,rightMargin=27,
                          topMargin=62,bottomMargin=43,title='ONTERA - '+report.upper(),
                          author='ONTERA')
    emitted=datetime.now(ZoneInfo('America/Sao_Paulo')).strftime('%d/%m/%Y às %H:%M')
    def safe(value):
        if value is None: return ''
        if isinstance(value,date): value=value.strftime('%d/%m/%Y')
        # Paragraph interpreta marcação: dados cadastrados devem ser texto literal.
        raw=''.join(ch if ch.isprintable() or ch in '\n\t' else ' ' for ch in str(value))
        return escape(raw.upper()).replace('\n','<br/>')
    def frame(canvas,doc):
        w,h=page_size
        canvas.saveState()
        canvas.setFillColor(navy)
        canvas.rect(0,h-46,w,46,stroke=0,fill=1)
        canvas.setFillColor(colors.white)
        canvas.setFont('Helvetica-Bold',17)
        canvas.drawString(33,h-28,'ONTERA')
        canvas.setFont('Helvetica',10)
        canvas.drawString(128,h-27,'GESTÃO DE EMPRÉSTIMOS | RELATÓRIOS GERENCIAIS')
        canvas.setFont('Helvetica',9)
        canvas.drawRightString(w-33,h-27,emitted)
        canvas.setStrokeColor(border)
        canvas.line(33,32,w-33,32)
        canvas.setFillColor(muted)
        canvas.setFont('Helvetica',8)
        canvas.drawString(33,19,'ONTERA | '+report.upper())
        canvas.drawRightString(w-33,19,f'PÁGINA {doc.page}')
        canvas.restoreState()
    title=ParagraphStyle('RelTitle',fontName='Helvetica-Bold',fontSize=18,leading=21,textColor=navy,spaceAfter=10)
    meta=ParagraphStyle('RelMeta',fontName='Helvetica',fontSize=9,leading=12,textColor=muted,spaceAfter=5)
    summary=ParagraphStyle('RelSummary',fontName='Helvetica-Bold',fontSize=10,leading=13,textColor=blue,spaceAfter=10)
    header=ParagraphStyle('RelHeader',fontName='Helvetica-Bold',fontSize=8,leading=10,textColor=colors.white)
    body=ParagraphStyle('RelCell',fontName='Helvetica',fontSize=8,leading=10,textColor=navy,splitLongWords=True)
    numeric=ParagraphStyle('RelNumber',parent=body,alignment=2)
    story=[Paragraph(safe(report),title)]
    for label,value in filtros:
        story.append(Paragraph('<b>'+safe(label)+':</b> '+safe(value),meta))
    parts=[f'REGISTROS: {len(registros)}']+[str(label)+': '+str(value) for label,value in resumo]
    story.append(Paragraph(safe('  |  '.join(parts)),summary))
    if observacao:
        story.append(Paragraph(safe(observacao),meta))
    story.append(Spacer(1,5))
    if not registros:
        story.append(Paragraph('NENHUM REGISTRO PARA OS FILTROS SELECIONADOS.',body))
    else:
        cols=list(registros[0].keys())
        def weight(col):
            name=col.upper()
            if name=='CLIENTE': return 2.3
            if name=='CPF/CNPJ': return 1.35
            if name=='TELEFONE': return 1.2
            if name=='SITUAÇÃO': return 1.45
            if name in ('PARCELA','PARCELAS','CONTRATOS','ESTORNADO'): return .8
            if name in ('CONTRATO ORIGINAL','NOVO ACORDO'): return .95
            if name.endswith('(R$)'): return 1.25 if len(name)>20 else 1.15
            return 1.05
        weights=[weight(col) for col in cols]
        if len(cols)>=9 and any(col.upper()=='CLIENTE' for col in cols):
            # Relatórios muito largos: concentre espaço extra nos campos textuais.
            weights=[7.5 if col.upper()=='CLIENTE' else 3.5 if col.upper()=='SITUAÇÃO' else .45 for col in cols]
        # Evita quebrar palavras do cabeçalho e identificadores curtos.
        min_widths=[]
        for col in cols:
            name=col.upper()
            minimum=max(stringWidth(word,'Helvetica-Bold',8) for word in name.split())+12
            if name.endswith('(R$)') or name in ('CPF/CNPJ','TELEFONE','EMISSÃO','VENCIMENTO','DATA','CONTRATO','CONTRATO ORIGINAL','NOVO ACORDO'):
                values=(record.get(col) for record in registros)
                value_width=max((stringWidth(money(v) if name.endswith('(R$)') else str(v),'Helvetica',8) for v in values if v is not None),default=0)
                minimum=max(minimum,min(95,value_width+12))
            min_widths.append(minimum)
        available=doc.width-12
        extra=available-sum(min_widths)
        if extra>=0:
            widths=[minimum+extra*w/sum(weights) for minimum,w in zip(min_widths,weights)]
        else:
            widths=[available*minimum/sum(min_widths) for minimum in min_widths]
        table_rows=[[Paragraph(safe(col),header) for col in cols]]
        for record in registros:
            line=[]
            for col in cols:
                value=record.get(col)
                is_money=col.upper().endswith('(R$)')
                formatted=money(value) if is_money and value is not None else value
                line.append(Paragraph(safe(formatted),numeric if is_money else body))
            table_rows.append(line)
        table=LongTable(table_rows,colWidths=widths,repeatRows=1,hAlign='LEFT',
                        splitByRow=1,splitInRow=1)
        table.setStyle(TableStyle([
            ('BACKGROUND',(0,0),(-1,0),blue),
            ('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,colors.HexColor('#F0F5FA')]),
            ('VALIGN',(0,0),(-1,-1),'TOP'),
            ('LEFTPADDING',(0,0),(-1,-1),5),('RIGHTPADDING',(0,0),(-1,-1),5),
            ('TOPPADDING',(0,0),(-1,-1),6),('BOTTOMPADDING',(0,0),(-1,-1),6),
            ('LINEBELOW',(0,0),(-1,0),.6,navy),
            ('LINEBELOW',(0,1),(-1,-1),.25,border),
        ]))
        story.append(table)
    doc.build(story,onFirstPage=frame,onLaterPages=frame)
    return out.getvalue()

def replace_xml(raw,mapping):
    root=etree.fromstring(raw); ns={'w':'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
    for p in root.xpath('//w:p',namespaces=ns):
        nodes=p.xpath('.//w:t[ancestor::w:p[1]=$p]',namespaces=ns,p=p)
        for old,new in mapping.items():
            while True:
                texts=[t.text or '' for t in nodes]; s=''.join(texts); start=s.find(old)
                if start<0: break
                end=start+len(old); pos=0; inserted=False
                for t,txt in zip(nodes,texts):
                    stop=pos+len(txt)
                    if pos<end and stop>start:
                        t.text=txt[:max(0,start-pos)]+(new if not inserted else '')+txt[max(0,end-pos):]; inserted=True
                    pos=stop
                if old in new: break
    return etree.tostring(root,encoding='UTF-8',xml_declaration=True,standalone=True)
class SignatureSpace(Spacer):
    def __init__(self, height, role, positions):
        super().__init__(1,height)
        self.role=role
        self.positions=positions
    def drawOn(self, canvas, x, y, _sW=0):
        if self.positions is not None:
            px,py=canvas.absolutePosition(x+8,y+self.height-5)
            w,h=canvas._pagesize
            self.positions.append((self.role, {'x':f'{100*px/w:.3f}', 'y':f'{100*(h-py)/h:.3f}', 'z':canvas.getPageNumber(), 'element':'SIGNATURE'}))
        super().drawOn(canvas,x,y,_sW)

def contract(l,p,c,items,positions=None):
    total=sum(x['capital']+x['interest'] for x in items); vals=[x['capital']+x['interest'] for x in items]; d=l['issued']; months='janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro'.split()
    m={'[CODIGO 6 DIG ALEATORIO]':str(l['id']),'[NOME COMPLETO DO DEVEDOR]':p['name'],'[ENDEREÇO COMPLETO DO DEVEDOR]':p['address'],'[CPF DO DEVEDOR]':p['tax'],'[RG DO DEVEDOR]':p['rg'],'[VALOR TOTAL DA DIVIDA]':money(total),'[VALOR TOTAL DA DIVIDA POR EXTENSO]':ext(total),'[NUMERO DE PARCELAS CONFORME O CONTRATO CADASTRADO':str(len(items)),'[VALOR DA PARCELA, E COM VALOR POR EXTENSO]':money(vals[0])+' ('+ext(vals[0])+')' if len(set(vals))==1 else 'variável, conforme cronograma anexo','[DATA DE VENCIMENTO DAS PARCELAS ]':'conforme cronograma anexo','[DIA]':str(d.day),'[MÊS]':'de '+months[d.month-1]+' de','[ANO]':str(d.year),'ONTERA AGROPECUARIA HOLDING LTDA':c['name'],'pessoa jurídica de direito privado':c['qualification'],'AVENIDA PAULISTA, 726 - SALA 1202, BELA VISTA - SÃO PAULO/SP, CEP: 01.310-100':c['address'],'CNPJ/MF sob nº 52.404.676/0001-44':('CPF' if len(''.join(filter(str.isdigit,c['tax'])))==11 else 'CNPJ')+' sob nº '+c['tax']}
    m.update({'Geraldo Magela Ferreira':'GERALDO MAGELA FERREIRA','Elysna C Machado':'ELYSNA C MACHADO'})
    m.pop('[VALOR DA PARCELA, E COM VALOR POR EXTENSO]')
    m.pop('[DATA DE VENCIMENTO DAS PARCELAS ]')
    m['no valor de R$ [VALOR DA PARCELA, E COM VALOR POR EXTENSO] vencendo em [DATA DE VENCIMENTO DAS PARCELAS ]']='com os seguintes valores e vencimentos: '+ '; '.join(f"{x['number']}ª parcela: R$ {money(v)} ({ext(v)}), vencimento em {x['due']:%d/%m/%Y}" for x,v in zip(items,vals))
    if l['notes']=='Única':
        m['Para cada parcela descrita na\u00a0Cláusula 3, o\u00a0DEVEDOR\u00a0apresenta uma nota promissória, que custodiadas pelo\u00a0CREDOR, serão resgatadas na data de vencimento de cada parcela correspondente.'] = f'O DEVEDOR apresenta uma única nota promissória no valor total de R$ {money(total)} ({ext(total)}), com vencimento em {min(x["due"] for x in items):%d/%m/%Y}. O cronograma de pagamento da Cláusula 3 permanece aplicável.'
        m['quando do resgate das respectivas notas promissórias pelo\u00a0DEVEDOR'] = 'conforme os vencimentos pactuados na Cláusula 3'
    b=BytesIO()
    with ZipFile(Path(__file__).with_name('modelo.docx')) as src, ZipFile(b,'w') as dst:
        for f in src.infolist():
            raw=src.read(f.filename)
            if f.filename=='word/document.xml' or (f.filename.startswith(('word/header','word/footer')) and f.filename.endswith('.xml')): raw=replace_xml(raw,m)
            dst.writestr(f,raw)
    doc=Document(b)
    out=BytesIO(); story=[]
    body=ParagraphStyle('body',fontName='Helvetica',fontSize=11,leading=15,spaceAfter=7)
    title=ParagraphStyle('title',parent=body,fontName='Helvetica-Bold',fontSize=14,leading=18,alignment=1,spaceAfter=18)
    story.append(Paragraph(f'Contrato nº {l["id"]}',body))
    paragraphs=[line.strip() for p in doc.paragraphs for line in p.text.splitlines() if line.strip()]
    i=0; signature_index=0
    while i<len(paragraphs):
        line=paragraphs[i]
        if line.startswith('____'):
            block=[SignatureSpace(90,signature_index,positions),Table([['']],colWidths=[430],rowHeights=[1],hAlign='LEFT',style=TableStyle([('LINEBELOW',(0,0),(-1,-1),0.8,colors.black)]))]
            i+=1
            while i<len(paragraphs) and not paragraphs[i].startswith('____'):
                block.append(Paragraph(escape(paragraphs[i]),body)); i+=1
            story.append(KeepTogether(block)); signature_index+=1
        else:
            story.append(Paragraph(escape(line),title if 'INSTRUMENTO PARTICULAR' in line else body)); i+=1
    def footer(canvas,doc):
        canvas.setFont('Helvetica',9); canvas.drawCentredString(A4[0]/2,25,f'Página {doc.page}')
    SimpleDocTemplate(out,pagesize=A4,rightMargin=45,leftMargin=45,topMargin=45,bottomMargin=45).build(story,onFirstPage=footer,onLaterPages=footer)
    return out.getvalue()
def notes(l,p,c,items,unique,positions=None):
    out=BytesIO(); story=[]; groups=[items] if unique else [[x] for x in items]
    body=ParagraphStyle('note',fontName='Helvetica',fontSize=11,leading=16,spaceAfter=9)
    heading=ParagraphStyle('heading',parent=body,fontName='Helvetica-Bold',fontSize=17,leading=22,alignment=1)
    def para(t): return Paragraph(escape(t),body)
    for j,g in enumerate(groups):
        if j: story.append(PageBreak())
        v=sum(x['capital']+x['interest'] for x in g); due=min(x['due'] for x in g)
        content=[Paragraph('NOTA PROMISSÓRIA',heading),Spacer(1,10),Table([[para(f'Nº {l["id"]}/{j+1:03d}'),para(f'Vencimento: {due:%d/%m/%Y}'),para(f'R$ {money(v)}')]],colWidths=[130,190,175],style=TableStyle([('GRID',(0,0),(-1,-1),0.7,colors.black),('VALIGN',(0,0),(-1,-1),'MIDDLE'),('TOPPADDING',(0,0),(-1,-1),8)])),Spacer(1,16),para(f'No dia {due:%d/%m/%Y}, pagarei por esta única via de NOTA PROMISSÓRIA a {c["name"]}, CPF/CNPJ {c["tax"]}, ou à sua ordem, a quantia de R$ {money(v)} ({ext(v)}), em moeda corrente nacional.'),para(f'Praça de pagamento: {c["city"]}'),para(f'Emitente: {p["name"]}'),para(f'CPF/CNPJ: {p["tax"]}'),para(f'Endereço: {p["address"]}'),para(f'Local e data de emissão: {p["city"]}, {l["issued"]:%d/%m/%Y}'),KeepTogether([SignatureSpace(90,0,positions),Table([['']],colWidths=[430],rowHeights=[1],hAlign='LEFT',style=TableStyle([('LINEBELOW',(0,0),(-1,-1),0.8,colors.black)])),para('Assinatura do emitente')])]
        story.extend(content)
    SimpleDocTemplate(out,pagesize=A4,leftMargin=50,rightMargin=50,topMargin=55,bottomMargin=45).build(story)
    return out.getvalue()
def autentique_request(payload, pdf=None, *, allow_partial=False):
    import requests, json
    headers={'Authorization':'Bearer '+str(config('AUTENTIQUE_API_TOKEN'))}
    url='https://api.autentique.com.br/v2/graphql'
    if pdf is None:
        r=requests.post(url,headers=headers,json=payload,timeout=30)
    else:
        r=requests.post(url,headers=headers,data={'operations':json.dumps(payload),'map':json.dumps({'file':['variables.file']})},files={'file':('contrato.pdf',pdf,'application/pdf')},timeout=60)
    r.raise_for_status(); result=r.json()
    if not isinstance(result.get('data'),dict) or (result.get('errors') and not allow_partial): raise ValueError('API recusou a operação; confira o painel Autentique.')
    data=result['data']
    if result.get('errors'):
        # Uma falha parcial pode anular campos de assinatura. Não sobrescrever
        # o histórico dos documentos afetados, mas aproveitar os demais.
        paths=[e.get('path') for e in result['errors'] if isinstance(e,dict)]
        if len(paths)!=len(result['errors']) or any(not isinstance(path,list) or not path or not isinstance(path[0],str) for path in paths):
            raise ValueError('Consulta Autentique incompleta.')
        failed={path[0] for path in paths}
        data={k:v for k,v in data.items() if k not in failed}
    return data

def combined_pdf(l,p,c,items):
    from pypdf import PdfReader, PdfWriter
    contract_positions=[]; note_positions=[]
    sources = [BytesIO(contract(l,p,c,items,contract_positions)), BytesIO(notes(l,p,c,items,l['notes']=='Única',note_positions))]
    writer = PdfWriter()
    readers = [PdfReader(source) for source in sources]
    for reader in readers:
        for page in reader.pages:
            writer.add_page(page)
    out = BytesIO()
    writer.write(out)
    result = out.getvalue()
    if len(PdfReader(BytesIO(result)).pages) != sum(len(r.pages) for r in readers):
        raise ValueError('Quantidade de páginas divergente.')
    if [role for role,_ in contract_positions] != [0,1,2,3] or [role for role,_ in note_positions] != [0]:
        raise ValueError('Campos de assinatura inesperados no modelo.')
    positions=[[] for _ in range(4)]
    for role,pos in contract_positions:
        positions[role].append(pos)
    for role,pos in note_positions:
        positions[role].append(dict(pos,z=pos['z']+len(readers[0].pages)))
    return result,positions

def signature_panel(l,p,c,items):
    import re, json
    from psycopg.types.json import Jsonb
    lid=l['id']
    st.subheader('ASSINATURA ELETRÔNICA — AUTENTIQUE')
    existing=query('SELECT * FROM signature_requests WHERE loan=%s',(lid,))
    if existing:
        st.info('SOLICITAÇÃO JÁ REGISTRADA. CONSULTE O MENU ASSINATURAS.'); return
    if not config('AUTENTIQUE_API_TOKEN'):
        st.info('Configure AUTENTIQUE_API_TOKEN nos Secrets para habilitar o envio.'); return
    if l['notes']!='Única' or not items:
        st.warning('Envio combinado disponível somente para contratos com promissória única.'); return
    try: pdf,positions=combined_pdf(l,p,c,items)
    except Exception as exc:
        import logging
        logging.exception('Falha ao preparar PDF combinado')
        st.error('NÃO FOI POSSÍVEL PREPARAR O PDF COMBINADO: '+type(exc).__name__)
        st.caption('Consulte os logs administrativos do Streamlit para o detalhe técnico.')
        return
    st.download_button('CONFERIR PDF COMBINADO',pdf,f'ontera_{lid}.pdf',mime='application/pdf',key=f'combined_{lid}')
    st.caption('POSICIONAMENTO AUTOMÁTICO: 4 ASSINATURAS NO TERMO E 1 NA PROMISSÓRIA.')
    with st.form(f'sign_form_{lid}'):
        signers=[]; valid=True; names=[]
        for i,(role,person) in enumerate([('CLIENTE',p),('CREDOR / REPRESENTANTE',c),('TESTEMUNHA 1',{'name':'GERALDO MAGELA FERREIRA'}),('TESTEMUNHA 2',{'name':'ELYSNA C MACHADO'})]):
            st.markdown('**'+role+'**')
            name=st.text_input('NOME COMPLETO',value=person.get('name') or '',key=f'sn_{lid}_{i}',disabled=i>=2).strip().upper()
            s={'action':'SIGN' if i<2 else 'SIGN_AS_A_WITNESS','positions':positions[i]}
            if i==0:
                s['security_verifications']=[{'type':'MANUAL'}]
                st.info('VALIDAÇÃO DE IDENTIDADE OBRIGATÓRIA: DOCUMENTO COM FOTO E SELFIE, COM APROVAÇÃO MANUAL NO AUTENTIQUE.')
                channel=st.radio('ENVIO',['E-mail','WhatsApp','SMS','Link de assinatura'],horizontal=True,key=f'sc2_{lid}_{i}')
                email=st.text_input('E-MAIL (PARA ENVIO POR E-MAIL)',value=person.get('email') or '',key=f'se_{lid}_{i}').strip()
                phone=st.text_input('TELEFONE COM DDD (PARA SMS OU WHATSAPP)',value=person.get('phone') or '',key=f'sp_{lid}_{i}').strip()
                if channel=='E-mail':
                    valid=valid and bool(re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',email)); s['email']=email
                elif channel=='Link de assinatura':
                    s['name']=name
                else:
                    digits=re.sub(r'\D','',phone)
                    if len(digits) in (10,11): digits='55'+digits
                    valid=valid and len(digits) in (12,13) and digits.startswith('55'); s.update(phone='+'+digits,delivery_method='DELIVERY_METHOD_WHATSAPP' if channel=='WhatsApp' else 'DELIVERY_METHOD_SMS')
            else:
                st.caption('LINK INDIVIDUAL DE ASSINATURA — SEM ENVIO AUTOMÁTICO')
                s['name']=name
            valid=valid and bool(name); names.append(' '.join(name.split()).casefold()); signers.append(s)
        confirmed=st.checkbox('CONFIRMO OS QUATRO DESTINATÁRIOS, O PDF E QUE NÃO EXISTE SOLICITAÇÃO OU TÍTULO DUPLICADO.')
        submit=st.form_submit_button('SOLICITAR ASSINATURA')
    if not submit: return
    if not confirmed or not valid or len(set(names))!=4:
        st.error('Confirme o envio, informe quatro nomes distintos e o contato do cliente quando exigido pelo canal.'); return
    with db() as conn:
        if l.get('_renegotiation'):
            agreement=conn.execute('SELECT * FROM renegotiations WHERE new_loan=%s FOR UPDATE',(lid,)).fetchone()
            if not agreement or agreement['state']!='PENDENTE':
                st.error('ACORDO NÃO DISPONÍVEL PARA ENVIO.'); return
            if locked_source_snapshot(conn,agreement['source_loan'])!=agreement['source_snapshot']:
                conn.execute("UPDATE renegotiations SET state='REVISAR',review_reason=%s WHERE new_loan=%s",('SALDO ORIGINAL ALTERADO ANTES DO ENVIO. CANCELE A PROPOSTA E CRIE OUTRA.',lid))
                st.error('SALDO ORIGINAL ALTERADO. PROPOSTA NÃO ENVIADA.'); return
        reserved=conn.execute("INSERT INTO signature_requests(loan,state) VALUES(%s,'ENVIANDO') ON CONFLICT DO NOTHING RETURNING loan",(lid,)).fetchone()
    if not reserved: st.warning('Solicitação já registrada.'); return
    mutation='mutation($document: DocumentInput!, $signers: [SignerInput!]!, $file: Upload!) { createDocument(document:$document, signers:$signers, file:$file) { id name signatures { public_id name email action { name } link { short_link } } } }'
    try:
        with st.spinner('ENVIANDO AO AUTENTIQUE...'):
            result=autentique_request({'query':mutation,'variables':{'document':{'name':f'ONTERA CONTRATO {lid}'},'signers':signers,'file':None}},pdf)['createDocument']
            if not result or not result.get('id'): raise ValueError('Sem protocolo')
            result['_ontera']={'debtor_identity':{
                'name':names[0],'email':signers[0].get('email'),'phone':signers[0].get('phone')
            }}
            query("UPDATE signature_requests SET remote_id=%s,state='ENVIADO',details=%s WHERE loan=%s",(result['id'],Jsonb(result),lid))
    except Exception:
        query("UPDATE signature_requests SET state='CONFERIR NO AUTENTIQUE' WHERE loan=%s",(lid,))
        st.error('Envio não confirmado. Confira o painel Autentique antes de qualquer nova tentativa.'); return
    st.success('Solicitação registrada no Autentique. Consulte os links no menu ASSINATURAS.'); st.rerun()

# As situações da assinatura individual e do documento inteiro são independentes.
SIGNATURE_REFRESH_SECONDS = 180
SIGNATURE_REFRESH_BATCH = 10
SIGNATURE_QUERY_FIELDS = """
    id name files { signed }
    signatures {
        public_id name email action { name } link { short_link }
        user { id name email phone } user_data { name email phone }
        positions { element x y z }
        viewed { created_at } signed { created_at } rejected { created_at }
        signed_unapproved { created_at } biometric_approved { created_at }
        biometric_rejected { created_at }
    }
"""
SIGNATURE_LABELS = {
    'CONCLUIDA': 'CONCLUÍDA',
    'VALIDACAO_PENDENTE': 'ASSINATURA REALIZADA — AGUARDANDO VALIDAÇÃO',
    'VALIDACAO_RECUSADA': 'VALIDAÇÃO DE IDENTIDADE RECUSADA',
    'RECUSADA': 'RECUSADA',
    'PENDENTE': 'PENDENTE',
    'NAO_CONSULTADA': 'NÃO CONSULTADA',
    'NAO_IDENTIFICADA': 'SIGNATÁRIO NÃO IDENTIFICADO',
}

def event_timestamp(s, key):
    value=s.get(key)
    if not isinstance(value,dict) or not value.get('created_at'):
        return None
    try:
        from datetime import timezone
        stamp=datetime.fromisoformat(str(value['created_at']).replace('Z','+00:00'))
        if stamp.tzinfo is None: stamp=stamp.replace(tzinfo=timezone.utc)
        return stamp.timestamp()
    except (ValueError,TypeError,OverflowError):
        return None

def individual_signature_state(s):
    signed=event_timestamp(s,'signed')
    unapproved=event_timestamp(s,'signed_unapproved')
    approved=event_timestamp(s,'biometric_approved')
    rejected_bio=event_timestamp(s,'biometric_rejected')
    rejected=event_timestamp(s,'rejected')
    # Se houver eventos de uma nova tentativa, prevalece o evento de assinatura/
    # verificação mais recente. Uma aprovação isolada não prova assinatura.
    positive=[t for t in (signed,approved,unapproved) if t is not None]
    if rejected is not None and (not positive or rejected>=max(positive)):
        return 'RECUSADA'
    if rejected_bio is not None and (not positive or rejected_bio>=max(positive)):
        return 'VALIDACAO_RECUSADA'
    if unapproved is not None and (signed is None or unapproved>signed):
        if approved is not None and approved>=unapproved:
            return 'CONCLUIDA'
        return 'VALIDACAO_PENDENTE'
    if signed is not None:
        return 'CONCLUIDA'
    if all(key not in s for key in ('signed','signed_unapproved','rejected')):
        return 'NAO_CONSULTADA'
    return 'PENDENTE'

def sig_norm_name(value):
    import unicodedata
    return ' '.join(''.join(c for c in unicodedata.normalize('NFKD',str(value or '')) if not unicodedata.combining(c)).casefold().split())

def sig_norm_phone(value):
    digits=''.join(c for c in str(value or '') if c.isdigit())
    if len(digits) in (10,11): digits='55'+digits
    return digits if len(digits) in (12,13) else ''

def signature_fields(signature,field):
    sources=[signature,signature.get('user') or {},signature.get('user_data') or {}]
    normalize={'name':sig_norm_name,'email':lambda x:str(x or '').strip().casefold(),'phone':sig_norm_phone}[field]
    return {v for item in sources if isinstance(item,dict) for v in [normalize(item.get(field))] if v}

def identify_debtor_signature(signatures,entry,meta):
    # Em contratos das versões com posições automáticas, somente o devedor
    # assina o termo e a promissória: duas páginas distintas.
    positioned=[]
    for s in signatures:
        pages={str(pos.get('z')) for pos in (s.get('positions') or [])
               if isinstance(pos,dict) and str(pos.get('element') or '').upper()=='SIGNATURE' and pos.get('z') is not None}
        if len(pages)>=2: positioned.append(s)
    if len(positioned)==1: return positioned[0]
    saved_id=meta.get('debtor_public_id')
    if saved_id:
        matching=[s for s in signatures if s.get('public_id')==saved_id]
        if len(matching)==1: return matching[0]
    other_names={sig_norm_name(x) for x in (entry.get('creditor_name'),'GERALDO MAGELA FERREIRA','ELYSNA C MACHADO') if x}
    candidates=[s for s in signatures
                if sig_norm_name(s.get('name')) not in other_names
                and sig_norm_name((s.get('action') or {}).get('name')) not in ('sign_as_a_witness','testemunhar','testemunha')]
    submitted=meta.get('debtor_identity') or {}
    registered={'name':entry.get('debtor_name'),'email':entry.get('debtor_email'),'phone':entry.get('debtor_phone')}
    for identity in (submitted,registered):
        # Não usar ordem do retorno nem estado da assinatura para inferir papel.
        contacts=[]
        for field,value in [('email',str(identity.get('email') or '').strip().casefold()),('phone',sig_norm_phone(identity.get('phone')))]:
            if value:
                matches=[s for s in candidates if value in signature_fields(s,field)]
                if len(matches)==1: contacts.append(matches[0])
        if contacts:
            if all(s is contacts[0] for s in contacts): return contacts[0]
            return None
        name=sig_norm_name(identity.get('name'))
        if name:
            matches=[s for s in candidates if name in signature_fields(s,'name')]
            if len(matches)==1: return matches[0]
    return None

def signature_details(entry):
    value=entry.get('details')
    return value if isinstance(value,dict) else {}

def document_signature_state(signatures):
    states=[individual_signature_state(s) for s in signatures]
    if any(state in ('RECUSADA','VALIDACAO_RECUSADA') for state in states): return 'RECUSADO'
    # O estado global só fecha com todas as assinaturas informadas concluídas,
    # e pelo menos os quatro signatários originalmente exigidos.
    if len(states)>=4 and all(state=='CONCLUIDA' for state in states): return 'ASSINADO'
    return 'PENDENTE'

def sync_signature_entries(entries):
    """Consulta documentos existentes, nunca cria ou reenvia uma solicitação."""
    import json,time
    from psycopg.types.json import Jsonb
    if not entries: return 0,0
    fields=' '.join(SIGNATURE_QUERY_FIELDS.split())
    aliases={f'doc_{i}':entry for i,entry in enumerate(entries)}
    q='query { '+' '.join(alias+': document(id:'+json.dumps(str(entry['remote_id']))+') { '+fields+' }' for alias,entry in aliases.items())+' }'
    try:
        result=autentique_request({'query':q},allow_partial=True)
    except Exception:
        return 0,len(entries)
    ok=0
    for alias,entry in aliases.items():
        document=result.get(alias)
        if not isinstance(document,dict) or str(document.get('id'))!=str(entry['remote_id']) or not isinstance(document.get('signatures'),list) or not document['signatures']:
            continue
        if not all(isinstance(s,dict) for s in document['signatures']): continue
        try:
            old=signature_details(entry)
            meta=dict(old.get('_ontera') or {})
            debtor=identify_debtor_signature(document['signatures'],entry,meta)
            if debtor and debtor.get('public_id'): meta['debtor_public_id']=debtor['public_id']
            elif debtor is None: meta.pop('debtor_public_id',None)
            meta['last_checked']=time.time()
            document=dict(document,_ontera=meta)
            state=document_signature_state(document['signatures'])
            if entry.get('agreement_state')=='PENDENTE':
                with db() as conn:
                    saved=conn.execute('UPDATE signature_requests SET state=%s,details=%s WHERE loan=%s AND remote_id=%s RETURNING loan',
                        (state,Jsonb(document),entry['loan'],entry['remote_id'])).fetchone()
                    # O documento inteiro continua com seu próprio status.
                    # Ativação financeira depende exclusivamente da assinatura
                    # CONFIRMADA do devedor identificado nesta consulta à API.
                    debtor_confirmed=debtor is not None and individual_signature_state(debtor)=='CONCLUIDA'
                    if saved and debtor_confirmed:
                        agreement_state=activate_agreement(conn,entry['loan'],entry['remote_id'],debtor_confirmed)
                    else: agreement_state=entry.get('agreement_state')
                entry['agreement_state']=agreement_state
            else:
                saved=query('UPDATE signature_requests SET state=%s,details=%s WHERE loan=%s AND remote_id=%s RETURNING loan',
                        (state,Jsonb(document),entry['loan'],entry['remote_id']))
            if not saved: continue
            entry['details']=document;entry['state']=state
            ok+=1
        except Exception:
            continue
    return ok,len(entries)-ok

def signature_last_checked(entry):
    try: return float((signature_details(entry).get('_ontera') or {}).get('last_checked') or 0)
    except (ValueError,TypeError): return 0

def signature_date_label(stamp):
    if stamp is None: return ''
    return datetime.fromtimestamp(stamp,ZoneInfo('America/Sao_Paulo')).strftime('%d/%m/%Y às %H:%M')

@st.fragment(run_every=SIGNATURE_REFRESH_SECONDS)
def signatures_page():
    import time
    st.title('ASSINATURAS')
    name,document=debtor_search_fields('signatures')
    entries=query('''SELECT sr.*, p.name AS debtor_name, p.tax AS debtor_tax, p.email AS debtor_email,
                    p.phone AS debtor_phone, c.name AS creditor_name, rn.state AS agreement_state
                    FROM signature_requests sr LEFT JOIN loans l ON l.id=sr.loan
                    LEFT JOIN people p ON p.id=l.client LEFT JOIN people c ON c.id=l.creditor
                    LEFT JOIN renegotiations rn ON rn.new_loan=l.id ORDER BY sr.created_at DESC''')
    if not entries: st.info('Nenhuma solicitação registrada.'); return
    token=bool(config('AUTENTIQUE_API_TOKEN'))
    attempts=st.session_state.setdefault('ontera_signature_attempts',{})
    now=time.time()
    if token:
        st.caption('ATUALIZAÇÃO AUTOMÁTICA AO ABRIR A ABA E A CADA 3 MINUTOS, EM LOTES DE ATÉ 10 CONTRATOS. OS DADOS SÃO CONFIRMADOS NO AUTENTIQUE.')
        due=[entry for entry in entries if entry['remote_id']
             and (entry['state']!='ASSINADO' or not signature_last_checked(entry) or entry.get('agreement_state')=='PENDENTE')
             and now-max(signature_last_checked(entry),attempts.get(str(entry['remote_id']),0))>=SIGNATURE_REFRESH_SECONDS]
        due.sort(key=lambda e:max(signature_last_checked(e),attempts.get(str(e['remote_id']),0)))
        if due:
            batch=due[:SIGNATURE_REFRESH_BATCH]
            for entry in batch: attempts[str(entry['remote_id'])]=now
            with st.spinner('CONSULTANDO SITUAÇÃO DAS ASSINATURAS...'):
                ok,failed=sync_signature_entries(batch)
            if failed: st.warning(f'{failed} CONSULTA(S) NÃO CONFIRMADA(S). MANTIDAS AS ÚLTIMAS INFORMAÇÕES DISPONÍVEIS.')
    else:
        st.info('CONFIGURE O TOKEN AUTENTIQUE PARA ATUALIZAR AS ASSINATURAS.')
    try:
        visible=filter_debtor_records(entries,name,document,name_key='debtor_name',tax_key='debtor_tax')
    except ValueError as exc:
        st.warning(str(exc)); return
    if not visible:
        st.info('NENHUMA SOLICITAÇÃO DE ASSINATURA ENCONTRADA PARA OS FILTROS INFORMADOS.'); return
    if name or document: st.caption(f'{len(visible)} CONTRATO(S) ENCONTRADO(S)')
    for entry in visible:
        lid=entry['loan'];remote=entry['remote_id']
        details=signature_details(entry); meta=details.get('_ontera') or {}
        signatures=details.get('signatures') or []
        debtor=identify_debtor_signature(signatures,entry,meta)
        debtor_state=individual_signature_state(debtor) if debtor is not None else ('NAO_IDENTIFICADA' if signatures else 'NAO_CONSULTADA')
        title_status=SIGNATURE_LABELS[debtor_state]
        with st.expander(f"CONTRATO {lid} — {(entry['debtor_name'] or 'CLIENTE NÃO LOCALIZADO').upper()} — CLIENTE: {title_status}"):
            if entry.get('debtor_tax'): st.write('CPF/CNPJ DO DEVEDOR:',entry['debtor_tax'])
            st.write('PROTOCOLO:',remote or 'NÃO CONFIRMADO')
            st.write('SITUAÇÃO DO DOCUMENTO:',entry['state'])
            if entry.get('agreement_state'): st.write('RENEGOCIAÇÃO:',RENEG_LABELS[entry['agreement_state']])
            if not remote:
                st.warning('Confira o painel Autentique. Reenvio automático bloqueado.'); continue
            if st.button('ATUALIZAR SITUAÇÃO',key=f'refresh_sig_{lid}',disabled=not token):
                attempts[str(remote)]=time.time()
                with st.spinner('CONSULTANDO AUTENTIQUE...'):
                    ok,failed=sync_signature_entries([entry])
                if ok: st.rerun()
                else: st.error('NÃO FOI POSSÍVEL CONFIRMAR A SITUAÇÃO NO AUTENTIQUE. DADOS ANTERIORES PRESERVADOS.')
            if signature_last_checked(entry):
                st.caption('ÚLTIMA CONSULTA CONFIRMADA: '+signature_date_label(signature_last_checked(entry)))
            if entry.get('agreement_state')=='ATIVADA':
                st.success('RENEGOCIAÇÃO ATIVADA NO FINANCEIRO — PARCELAS ORIGINAIS COM SALDO RENEGOCIADAS.')
                if entry['state']=='PENDENTE':
                    st.info('DEMAIS ASSINATURAS PODEM CONTINUAR PENDENTES NO AUTENTIQUE.')
                elif entry['state']=='RECUSADO':
                    st.warning('HÁ RECUSA NO DOCUMENTO. CONFIRA O AUTENTIQUE; NÃO HÁ ESTORNO AUTOMÁTICO.')
            if debtor_state=='CONCLUIDA':
                st.success('ASSINATURA DO CLIENTE: CONCLUÍDA')
            elif debtor_state=='VALIDACAO_PENDENTE':
                st.warning('CLIENTE ASSINOU — ETAPA DE ASSINATURA CONCLUÍDA. VALIDAÇÃO DE IDENTIDADE PENDENTE NO AUTENTIQUE.')
            elif debtor_state in ('RECUSADA','VALIDACAO_RECUSADA'):
                st.error('ASSINATURA DO CLIENTE: '+title_status)
            elif debtor_state=='NAO_IDENTIFICADA':
                st.warning('NÃO FOI POSSÍVEL IDENTIFICAR O CLIENTE ENTRE OS SIGNATÁRIOS. CONFIRA O PAINEL AUTENTIQUE.')
            else:
                st.info('ASSINATURA DO CLIENTE: '+title_status)
            # Cliente primeiro; demais signatários continuam visíveis separadamente.
            ordered=([debtor]+[s for s in signatures if s is not debtor]) if debtor is not None else signatures
            for idx,s in enumerate(ordered,1):
                status_code=individual_signature_state(s)
                name=(entry.get('debtor_name') if s is debtor else None) or s.get('name') or (s.get('user_data') or {}).get('name') or (s.get('user') or {}).get('name') or s.get('email') or 'SIGNATÁRIO'
                label=('CLIENTE — ' if s is debtor else '')+str(name)+' — '+SIGNATURE_LABELS[status_code]
                st.write(label)
                if status_code in ('CONCLUIDA','VALIDACAO_PENDENTE'):
                    dates=[t for t in (event_timestamp(s,'signed'),event_timestamp(s,'signed_unapproved')) if t is not None]
                    if dates: st.caption('ASSINATURA REGISTRADA EM '+signature_date_label(max(dates)))
                link=(s.get('link') or {}).get('short_link')
                if link:
                    st.code(link,language=None)
                    if link.startswith('https://'): st.link_button(f'ABRIR LINK DE ASSINATURA ({idx}) — {lid}',link)
                elif status_code in ('PENDENTE','NAO_CONSULTADA'):
                    st.caption('LINK NÃO DISPONÍVEL. ATUALIZE A SITUAÇÃO OU CONSULTE O PAINEL AUTENTIQUE.')
            if entry['state']=='ASSINADO' and (details.get('files') or {}).get('signed'):
                st.link_button(f'ABRIR PDF ASSINADO — {lid}',details['files']['signed'])
            st.link_button(f'PAINEL AUTENTIQUE — {lid}','https://painel.autentique.com.br/')

def emit_documents(l):
    if l.get('replacement_id'):
        st.info(f"CONTRATO RENEGOCIADO PELO ACORDO {l['replacement_id']}. NOVA EMISSÃO BLOQUEADA PARA EVITAR COBRANÇA DUPLICADA."); return
    l=dict(l)
    if not l.get('_renegotiation') and l.get('agreement_state'):
        l['_renegotiation']=stored_agreement_context(l)
    if l.get('_renegotiation'):
        state=l['_renegotiation']['state']
        if state!='PENDENTE':
            st.info('ACORDO '+RENEG_LABELS[state]+'. CONSULTE OS DOCUMENTOS ENVIADOS NA ABA ASSINATURAS.'); return
        st.caption('DOCUMENTOS DA RENEGOCIAÇÃO — AGUARDANDO ASSINATURA DO DEVEDOR.')
    p=query('SELECT * FROM people WHERE id=%s',(l['client'],))[0]
    c=query('SELECT * FROM people WHERE id=%s',(l['creditor'],))[0]
    items=query('SELECT * FROM installments WHERE loan=%s ORDER BY number',(l['id'],))
    st.caption('Minutas para revisão jurídica. Revise identidade visual, testemunhas e encargos fixos do modelo. Não emita novos títulos para dívida já representada por títulos vigentes.')
    if l['notes'] in ('Por parcela','Única'):
        try:
            st.download_button('Emitir Termo de Confissão de Dívida',contract(l,p,c,items),f"confissao_{l['id']}.pdf",mime='application/pdf',key=f"confissao_{l['id']}")
        except Exception as e:
            st.error(f'Não foi possível gerar a confissão: {type(e).__name__}: {e}')
    else:
        st.info('Confissão bloqueada: a cláusula 4 do modelo exige uma nota por parcela. Solicite revisão do modelo.')
    if l['notes']=='Por parcela': st.info('CONTRATO ANTERIOR: MANTIDO O MODELO ORIGINAL DE NOTAS POR PARCELA.')
    st.download_button('Emitir Nota Promissória',notes(l,p,c,items,l['notes']=='Única'),f"promissorias_{l['id']}.pdf",mime='application/pdf',key=f"nota_{l['id']}")
    signature_panel(l,p,c,items)
# Agreements use real loan IDs but are not financial receivables until activated.
# The original installments and all cash payments remain in their tables.
RENEG_LABELS={'PENDENTE':'AGUARDANDO DEVEDOR','ATIVADA':'ATIVADA',
              'REVISAR':'CONFERÊNCIA NECESSÁRIA','CANCELADA':'CANCELADA'}
AGREEMENT_FIELDS="""rn.state AS agreement_state, rn.source_loan, rn.original_balance,
    rn.agreed_total, rn.source_snapshot, rn.review_reason, old.new_loan AS replacement_id,
    old.agreed_total AS replacement_total, old.original_balance AS replacement_balance"""
AGREEMENT_JOINS=""" LEFT JOIN renegotiations rn ON rn.new_loan=l.id
    LEFT JOIN renegotiations old ON old.source_loan=l.id AND old.state='ATIVADA' """

def agreement_snapshot(data):
    return [{'id':int(x['id']),'number':int(x['number']),'due':x['due'].isoformat(),
             'saldo':str(dec(x['saldo'])),'pago':str(dec(x['pago'])),
             'encargos':str(dec(x['encargos'])),'desconto':str(dec(x['desconto']))}
            for x in sorted(data,key=lambda x:x['id']) if x['saldo']>0]

def stored_agreement_context(l):
    if l.get('source_loan') is None: return None
    return {'source_loan':l['source_loan'],'new_loan':l['id'],'state':l['agreement_state'],
            'original_balance':l['original_balance'],'agreed_total':l['agreed_total'],
            'source_snapshot':l['source_snapshot'],'review_reason':l.get('review_reason')}

def locked_source_snapshot(conn,source):
    # Same row lock used by payment processing; a payment or reversal cannot
    # slip between the snapshot check and activation.
    conn.execute('SELECT id FROM installments WHERE loan=%s ORDER BY id FOR UPDATE',(source,))
    return agreement_snapshot(conn.execute(VIEW+' WHERE i.loan=%s ORDER BY i.number',(source,)).fetchall())

def agreement_plan(source_balance, target, issued, rows):
    target=dec(target); base=min(dec(source_balance),target)
    if target<=0 or base<=0: raise ValueError('INFORME O TOTAL POSITIVO DO ACORDO.')
    if not rows or any(d is None or d<issued or v<=0 for _,d,v in rows):
        raise ValueError('TODAS AS PARCELAS PRECISAM TER VALOR POSITIVO E VENCIMENTO A PARTIR DA EMISSÃO.')
    if sum(v for _,_,v in rows)!=target: raise ValueError('A SOMA DAS PARCELAS DEVE SER IGUAL AO TOTAL DO ACORDO.')
    allocated=cumulative=Decimal(0); plan=[]
    for i,d,v in rows:
        cumulative+=v
        new_allocated=dec(base*cumulative/target)
        capital=new_allocated-allocated; allocated=new_allocated
        plan.append((i,d,capital,v-capital))
    return base,plan

def create_agreement(source, expected, target, issued, rows):
    from psycopg.types.json import Jsonb
    with db() as conn:
        original=conn.execute('SELECT * FROM loans WHERE id=%s FOR UPDATE',(source,)).fetchone()
        if not original: raise ValueError('CONTRATO ORIGINAL NÃO LOCALIZADO.')
        incoming=conn.execute('SELECT state FROM renegotiations WHERE new_loan=%s',(source,)).fetchone()
        if incoming and incoming['state']!='ATIVADA': raise ValueError('ESTE ACORDO AINDA NÃO ESTÁ ATIVO.')
        if conn.execute("SELECT new_loan FROM renegotiations WHERE source_loan=%s AND state<>'CANCELADA'",(source,)).fetchone():
            raise ValueError('JÁ EXISTE UMA RENEGOCIAÇÃO PARA ESTE CONTRATO.')
        current=locked_source_snapshot(conn,source)
        if not current or current!=expected: raise ValueError('SALDO ORIGINAL ALTERADO. ATUALIZE A CONSULTA E REFAÇA A PROPOSTA.')
        saldo=sum(Decimal(x['saldo']) for x in current)
        base,plan=agreement_plan(saldo,target,issued,rows)
        target=dec(target)
        code=secrets.randbelow(900000)+100000
        while conn.execute('SELECT id FROM loans WHERE id=%s',(code,)).fetchone(): code=secrets.randbelow(900000)+100000
        rate=dec((target-base)*100/base)
        conn.execute('INSERT INTO loans(id,client,creditor,principal,rate,method,frequency,issued,notes,penalty,mora) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',
                     (code,original['client'],original['creditor'],base,rate,'Renegociação','Personalizada',issued,'Única',original['penalty'] or 0,original['mora'] or 0))
        conn.execute('INSERT INTO renegotiations(new_loan,source_loan,original_balance,agreed_total,source_snapshot) VALUES(%s,%s,%s,%s,%s)',
                     (code,source,saldo,target,Jsonb(current)))
        for i,d,a,b in plan:
            conn.execute('INSERT INTO installments(loan,number,due,capital,interest) VALUES (%s,%s,%s,%s,%s)',(code,i,d,a,b))
    return code

def activate_agreement(conn, lid, remote_id, debtor_confirmed):
    """Only called inside the same transaction as confirmed Autentique status."""
    agreement=conn.execute('SELECT * FROM renegotiations WHERE new_loan=%s FOR UPDATE',(lid,)).fetchone()
    if not agreement or agreement['state']!='PENDENTE': return agreement['state'] if agreement else None
    reason=None
    if not debtor_confirmed:
        reason='NÃO FOI POSSÍVEL CONFIRMAR O SIGNATÁRIO DEVEDOR. CONFIRA O AUTENTIQUE.'
    elif locked_source_snapshot(conn,agreement['source_loan'])!=agreement['source_snapshot']:
        reason='O SALDO ORIGINAL FOI ALTERADO APÓS A PROPOSTA. NÃO HOUVE BAIXA NEM ATIVAÇÃO AUTOMÁTICA.'
    if reason:
        conn.execute("UPDATE renegotiations SET state='REVISAR',review_reason=%s WHERE new_loan=%s",(reason,lid))
        return 'REVISAR'
    conn.execute("UPDATE renegotiations SET state='ATIVADA',activated_at=now(),confirmed_remote_id=%s WHERE new_loan=%s AND state='PENDENTE'",(remote_id,lid))
    return 'ATIVADA'

def cancel_draft_agreement(lid):
    with db() as conn:
        row=conn.execute('SELECT * FROM renegotiations WHERE new_loan=%s FOR UPDATE',(lid,)).fetchone()
        if not row or row['state'] not in ('PENDENTE','REVISAR'):
            raise ValueError('PROPOSTA NÃO DISPONÍVEL PARA CANCELAMENTO.')
        if conn.execute('SELECT loan FROM signature_requests WHERE loan=%s',(lid,)).fetchone():
            raise ValueError('ACORDO JÁ ENVIADO OU COM ENVIO RESERVADO. CONFIRA O AUTENTIQUE ANTES DE QUALQUER CANCELAMENTO.')
        conn.execute("UPDATE renegotiations SET state='CANCELADA' WHERE new_loan=%s",(lid,))

def refresh_pending_agreements():
    import time
    if not config('AUTENTIQUE_API_TOKEN'): return
    # Check only agreements not yet activated. No mutation or resend to Autentique.
    entries=query("""SELECT sr.*,p.name AS debtor_name,p.email AS debtor_email,p.phone AS debtor_phone,
        c.name AS creditor_name,rn.state AS agreement_state FROM renegotiations rn
        JOIN signature_requests sr ON sr.loan=rn.new_loan JOIN loans l ON l.id=sr.loan
        JOIN people p ON p.id=l.client JOIN people c ON c.id=l.creditor
        WHERE rn.state='PENDENTE' AND sr.remote_id IS NOT NULL ORDER BY sr.created_at""")
    attempts=st.session_state.setdefault('ontera_signature_attempts',{})
    now=time.time()
    due=[e for e in entries if e.get('agreement_state')=='PENDENTE' and e.get('remote_id') and now-max(signature_last_checked(e),attempts.get(str(e['remote_id']),0))>=SIGNATURE_REFRESH_SECONDS]
    due.sort(key=lambda e:max(signature_last_checked(e),attempts.get(str(e['remote_id']),0)))
    if due:
        due=due[:SIGNATURE_REFRESH_BATCH]
        for e in due: attempts[str(e['remote_id'])]=now
        sync_signature_entries(due)

@st.fragment(run_every=SIGNATURE_REFRESH_SECONDS)
def renegotiations_page():
    st.title('RENEGOCIAÇÃO DE DÍVIDAS')
    refresh_pending_agreements()
    if notice:=st.session_state.pop('reneg_notice',None): st.success(notice)
    st.caption('O ACORDO É ATIVADO COM A ASSINATURA CONFIRMADA DO DEVEDOR, INDEPENDENTE DAS DEMAIS. AS PARCELAS ORIGINAIS COM SALDO SÃO RENEGOCIADAS, SEM RECEBIMENTO EM CAIXA. CONSULTA AUTOMÁTICA A CADA 3 MINUTOS NESTA ABA.')
    debtor=select_debtor('reneg')
    if debtor is None: return
    data=query(VIEW+" WHERE l.client=%s ORDER BY i.due,i.id",(debtor['id'],))
    debts=[x for x in data if x['saldo']>0]
    agreements=query("""SELECT rn.*,p.name AS cliente,sr.state AS signature_state,sr.remote_id,
        l.issued FROM renegotiations rn JOIN loans l ON l.id=rn.new_loan JOIN people p ON p.id=l.client
        LEFT JOIN signature_requests sr ON sr.loan=l.id
        WHERE l.client=%s ORDER BY rn.created_at DESC""",(debtor['id'],))
    if agreements:
        st.subheader('ACORDOS REGISTRADOS')
        st.dataframe(pd.DataFrame([{'ORIGINAL':x['source_loan'],'NOVO ACORDO':x['new_loan'],'SALDO ORIGINAL':money(x['original_balance']),
          'TOTAL DO ACORDO':money(x['agreed_total']),'SITUAÇÃO':RENEG_LABELS[x['state']], 'ASSINATURAS':x.get('signature_state') or 'NÃO ENVIADO'} for x in agreements]),hide_index=True)
        selected=st.selectbox('CONSULTAR ACORDO',agreements,index=None,format_func=lambda x:f"{x['new_loan']} — {RENEG_LABELS[x['state']]}",key='reneg_existing')
        if selected:
            lid=selected['new_loan']
            if selected.get('review_reason'): st.warning(selected['review_reason'])
            if selected.get('signature_state')=='RECUSADO':
                if selected['state']=='ATIVADA':
                    st.warning('HÁ RECUSA NO DOCUMENTO. O ACORDO JÁ ESTÁ ATIVO NO FINANCEIRO; CONFIRA O AUTENTIQUE. NÃO HÁ ESTORNO AUTOMÁTICO.')
                else:
                    st.warning('HÁ RECUSA NO DOCUMENTO. CONFIRA A ASSINATURA DO DEVEDOR NO AUTENTIQUE; A ATIVAÇÃO DEPENDE DA CONFIRMAÇÃO DE SUA ASSINATURA.')
            if selected['state']=='PENDENTE' and selected.get('remote_id') and st.button('ATUALIZAR ASSINATURAS',key=f'reneg_refresh_{lid}'):
                entries=query("""SELECT sr.*,p.name AS debtor_name,p.email AS debtor_email,p.phone AS debtor_phone,
                    c.name AS creditor_name,rn.state AS agreement_state FROM renegotiations rn JOIN signature_requests sr ON sr.loan=rn.new_loan
                    JOIN loans l ON l.id=sr.loan JOIN people p ON p.id=l.client JOIN people c ON c.id=l.creditor WHERE rn.new_loan=%s""",(lid,))
                ok,failed=sync_signature_entries(entries)
                if ok: st.rerun()
                else: st.error('NÃO FOI POSSÍVEL CONFIRMAR A SITUAÇÃO NO AUTENTIQUE.')
            if selected['state']=='PENDENTE' and not selected.get('signature_state'):
                l=query('SELECT * FROM loans WHERE id=%s',(lid,))[0]
                l['_renegotiation']=selected
                emit_documents(l)
            elif selected['state']=='PENDENTE':
                st.info('CONSULTE AS ASSINATURAS E OS LINKS NA ABA ASSINATURAS.')
            if selected['state'] in ('PENDENTE','REVISAR') and not selected.get('signature_state'):
                if st.checkbox('CONFIRMO CANCELAR A PROPOSTA NÃO ENVIADA',key=f'reneg_cancel_confirm_{lid}') and st.button('CANCELAR PROPOSTA',key=f'reneg_cancel_{lid}'):
                    try: cancel_draft_agreement(lid)
                    except ValueError as exc: st.error(str(exc))
                    else: st.rerun()
            elif selected['state']=='REVISAR':
                st.error('ACORDO ENVIADO: CONFERIR A SITUAÇÃO NO AUTENTIQUE E REGULARIZAR ANTES DE SUBSTITUIR A DÍVIDA.')
    open_source={x['source_loan'] for x in agreements if x['state']!='CANCELADA'}
    eligible=sorted({x['loan'] for x in debts if x['loan'] not in open_source})
    st.subheader('NOVO ACORDO')
    if not eligible: st.info('NENHUM CONTRATO COM SALDO DISPONÍVEL PARA NOVA RENEGOCIAÇÃO.'); return
    source=st.selectbox('CONTRATO ORIGINAL',eligible,index=None,format_func=lambda lid:f"{lid} — {next(x['cliente'] for x in debts if x['loan']==lid)} — R$ {money(sum(x['saldo'] for x in debts if x['loan']==lid))}",key='reneg_source')
    if source is None: return
    origin=[x for x in debts if x['loan']==source]
    snapshot=agreement_snapshot(origin)
    saldo=sum(x['saldo'] for x in origin)
    st.metric('SALDO ORIGINAL EM ABERTO','R$ '+money(saldo))
    st.dataframe(pd.DataFrame([{'PARCELA':x['number'],'VENCIMENTO':x['due'].strftime('%d/%m/%Y'),'SALDO (R$)':float(x['saldo'])} for x in origin]),hide_index=True)
    revision=st.session_state.get('reneg_revision',0); key=f'reneg_{source}_{revision}'
    a,b,c=st.columns(3)
    target=a.number_input('TOTAL DO NOVO ACORDO (R$)',min_value=0.01,value=float(saldo),step=0.01,format='%.2f',key=key+'_total')
    n=b.number_input('QUANTIDADE DE PARCELAS',min_value=1,max_value=360,value=1,step=1,key=key+'_count')
    issued=c.date_input('DATA DE EMISSÃO',value=today_br(),format='DD/MM/YYYY',key=key+'_issued')
    delta=dec(target)-saldo
    st.write('ACRÉSCIMO PACTUADO: R$ '+money(max(delta,Decimal(0)))+' | DESCONTO PACTUADO: R$ '+money(max(-delta,Decimal(0))))
    proposed=[]
    for i in range(1,n+1):
        a,b,c=st.columns([1,3,3])
        a.write(f'PARCELA {i:02d}')
        due=b.date_input('VENCIMENTO',value=None,format='DD/MM/YYYY',key=f'{key}_due_{i}')
        val=c.number_input('VALOR (R$)',min_value=0.0,value=None,step=0.01,format='%.2f',key=f'{key}_value_{i}')
        proposed.append((i,due,dec(val or 0)))
    st.write('SOMA DAS PARCELAS: R$ '+money(sum(x[2] for x in proposed)))
    error=None
    try: agreement_plan(saldo,target,issued,proposed)
    except ValueError as exc: error=str(exc)
    if error: st.caption(error)
    confirmed=st.checkbox('CONFIRMO O SALDO ORIGINAL, O CRONOGRAMA E QUE NÃO HÁ NOVA LIBERAÇÃO DE DINHEIRO.',key=key+'_confirm')
    if st.button('CRIAR ACORDO PARA ASSINATURA',disabled=bool(error) or not confirmed,key=key+'_save',type='primary'):
        try:
            code=create_agreement(source,snapshot,target,issued,proposed)
        except ValueError as exc: st.error(str(exc))
        except psycopg.Error: st.error('ACORDO NÃO CONFIRMADO. ATUALIZE A CONSULTA ANTES DE TENTAR NOVAMENTE.')
        else:
            st.session_state['reneg_notice']=f'ACORDO {code} REGISTRADO. CONSULTE-O ACIMA PARA EMITIR E ENVIAR O PDF.'
            st.session_state['reneg_revision']=revision+1
            st.rerun()

# Search existing clients without changing or duplicating their records.
def normalized_client_search_name(value):
    import unicodedata
    text=unicodedata.normalize('NFKD',str(value or '').casefold())
    return ' '.join(''.join(ch for ch in text if not unicodedata.combining(ch)).split())

def filter_client_records(people, name='', document='', code=''):
    import re
    name_tokens=normalized_client_search_name(name).split()
    document=str(document or '').strip()
    code=str(code or '').strip()
    digits=''
    if document:
        if not re.fullmatch(r'[0-9.\-/\s]+',document):
            raise ValueError('INFORME O CPF/CNPJ COM NÚMEROS, COM OU SEM PONTUAÇÃO.')
        digits=re.sub(r'[^0-9]','',document)
        if not digits:
            raise ValueError('INFORME OS NÚMEROS DO CPF/CNPJ.')
    if code and not re.fullmatch(r'[0-9]{6}',code):
        raise ValueError('INFORME O CÓDIGO COMPLETO DO CLIENTE, COM 6 DÍGITOS.')
    result=[]
    for person in people:
        if name_tokens and not all(token in normalized_client_search_name(person.get('name')) for token in name_tokens):
            continue
        if digits and re.sub(r'[^0-9]','',str(person.get('tax') or ''))!=digits:
            continue
        if code and str(person.get('client_code') or '')!=code:
            continue
        result.append(person)
    return result


# Shared debtor lookup: use the existing accent-insensitive client search,
# but require the complete document when CPF/CNPJ is supplied.
def filter_debtor_records(records, name='', document='', *, name_key='name', tax_key='tax'):
    import re
    document=str(document or '').strip()
    if document and (not re.fullmatch(r'[0-9.\-/\s]+',document)
                     or len(re.sub(r'[^0-9]','',document)) not in (11,14)):
        raise ValueError('INFORME UM CPF COM 11 DÍGITOS OU CNPJ COM 14 DÍGITOS.')
    candidates=[{'name':r.get(name_key),'tax':r.get(tax_key),'record':r} for r in records]
    return [r['record'] for r in filter_client_records(candidates,name,document)]

# Confirmação de limite: a autorização só vale para a versão atual do rascunho.
def loan_limit_token(client_id, principal, limit):
    """None significa que o capital está dentro de um limite cadastrado."""
    if principal is None:
        return None
    capital=dec(principal)
    registered=dec(limit) if limit is not None else None
    if registered is not None and capital<=registered:
        return None
    return (int(client_id),str(capital),str(registered) if registered is not None else None)


def reset_loan_limit_ack():
    st.session_state.pop('loan_form_limit_ack',None)
    st.session_state.pop('loan_form_limit_alerted',None)


def confirm_loan_limit(token):
    # Callback antes do rerun: preserva todos os demais campos do contrato.
    st.session_state['loan_form_limit_ack']=token


def loan_limit_acknowledged(client_id, principal, limit):
    token=loan_limit_token(client_id,principal,limit)
    return token is None or st.session_state.get('loan_form_limit_ack')==token


def loan_limit_alarm():
    """Alarme funcional de dois bipes breves, gerado em memória (sem dependências)."""
    import math,struct,wave
    sample_rate=16000
    output=BytesIO()
    samples=bytearray()
    for length,sound in ((.19,True),(.09,False),(.19,True),(.07,False)):
        count=int(sample_rate*length)
        for i in range(count):
            envelope=min(1.0,i/(sample_rate*.015),(count-1-i)/(sample_rate*.025))
            amplitude=0.18*envelope if sound else 0
            sample=int(32767*amplitude*math.sin(2*math.pi*880*i/sample_rate))
            samples.extend(struct.pack('<h',sample))
    with wave.open(output,'wb') as writer:
        writer.setnchannels(1); writer.setsampwidth(2); writer.setframerate(sample_rate)
        writer.writeframes(samples)
    return output.getvalue()


def mostrar_aviso_limite(client_id, principal, limit):
    """O aviso é exibido já no preenchimento do capital, antes de gravar."""
    state=st.session_state
    token=loan_limit_token(client_id,principal,limit)
    if token is None:
        reset_loan_limit_ack()
        if limit is not None:
            st.caption('LIMITE CADASTRADO: R$ '+money(dec(limit)))
        else:
            st.caption('LIMITE CADASTRADO: NÃO INFORMADO')
        return True
    if state.get('loan_form_limit_ack')!=token:
        state.pop('loan_form_limit_ack',None)
    acknowledged=state.get('loan_form_limit_ack')==token
    registered=Decimal(token[2]) if token[2] is not None else None
    capital=Decimal(token[1])
    with st.container(border=True,key='aviso_limite_emprestimo'):
        st.error('ATENÇÃO — CLIENTE SEM LIMITE SUFICIENTE' if registered is not None
                 else 'ATENÇÃO — CLIENTE SEM LIMITE CADASTRADO')
        a,b,c=st.columns(3)
        a.metric('LIMITE CADASTRADO','R$ '+money(registered) if registered is not None else 'NÃO INFORMADO')
        b.metric('CAPITAL SOLICITADO','R$ '+money(capital))
        c.metric('VALOR EXCEDENTE','R$ '+money(capital-registered) if registered is not None else 'NÃO CALCULÁVEL')
        if acknowledged:
            st.success('CIÊNCIA REGISTRADA PARA ESTE VALOR. VOCÊ PODE PROSSEGUIR COM O CONTRATO, SE NÃO HOUVER OUTROS BLOQUEIOS.')
        else:
            st.warning('CONFIRME QUE ESTÁ CIENTE PARA LIBERAR A EFETIVAÇÃO DESTE EMPRÉSTIMO.')
            first_alert=state.get('loan_form_limit_alerted')!=token
            state['loan_form_limit_alerted']=token
            try:
                st.audio(loan_limit_alarm(),format='audio/wav',autoplay=first_alert,loop=False)
            except Exception:
                # Um bloqueio de reprodução ou falha no dispositivo nunca libera o contrato.
                st.caption('AVISO SONORO INDISPONÍVEL. CONFIRA O AVISO VISUAL.')
            st.button('ESTOU CIENTE — LIBERAR EMPRÉSTIMO',key='loan_form_limit_confirm',type='primary',
                      on_click=confirm_loan_limit,args=(token,))
    return acknowledged


def clear_loan_form(include_search=False):
    # Reset the draft whenever a different debtor is searched/selected.
    prefixes=('loan_form_','manual_due_','manual_value_')
    if include_search: prefixes+=('loan_debtor_',)
    for k in list(st.session_state.keys()):
        if k.startswith(prefixes) or (include_search and k=='loan_cpf'):
            del st.session_state[k]

def reset_debtor_selection(prefix):
    st.session_state.pop(prefix+'_debtor_selected',None)
    reset_debtor_related(prefix)

def debtor_search_fields(prefix):
    a,b=st.columns([2,1])
    name=a.text_input('NOME DO DEVEDOR',placeholder='NOME COMPLETO OU PARCIAL',
                      key=prefix+'_debtor_name',on_change=reset_debtor_selection,args=(prefix,))
    document=b.text_input('CPF/CNPJ DO DEVEDOR',placeholder='COM OU SEM PONTUAÇÃO',
                          key=prefix+'_debtor_tax',on_change=reset_debtor_selection,args=(prefix,))
    return name.strip(),document.strip()

def select_debtor(prefix):
    name,document=debtor_search_fields(prefix)
    if not name and not document:
        st.info('INFORME O NOME COMPLETO OU PARCIAL DO DEVEDOR, OU O CPF/CNPJ.')
        return None
    try:
        # Validate the document even when the client table has no records.
        filter_debtor_records([],name,document)
        people=query("SELECT id,name,tax,client_code FROM people WHERE kind='cliente' ORDER BY name,id")
        matches=filter_debtor_records(people,name,document)
    except ValueError as exc:
        st.warning(str(exc)); return None
    if not matches:
        st.info('NENHUM CLIENTE ENCONTRADO PARA OS FILTROS INFORMADOS.')
        return None
    def label(person):
        code=person.get('client_code')
        return f"{person['name'].upper()} — CPF/CNPJ: {person['tax']}"+(f" — CÓDIGO: {code}" if code else '')
    if len(matches)==1:
        selected=matches[0]
    else:
        by_id={person['id']:person for person in matches}
        st.caption(f'{len(matches)} CLIENTES ENCONTRADOS. SELECIONE O DEVEDOR CORRETO.')
        selected_id=st.selectbox('SELECIONAR CLIENTE',list(by_id),index=None,
                                 format_func=lambda pid:label(by_id[pid]),
                                 key=prefix+'_debtor_selected',
                                 on_change=reset_debtor_related,args=(prefix,))
        if selected_id not in by_id: return None
        selected=by_id[selected_id]
    st.caption('CLIENTE LOCALIZADO: '+label(selected))
    return selected

def reset_debtor_related(prefix):
    # Keep the chosen client, but never carry a different client's agreement.
    if prefix=='reneg':
        st.session_state.pop('reneg_existing',None)
        st.session_state.pop('reneg_source',None)
    elif prefix=='loan':
        clear_loan_form()


def clear_client_search():
    # Form callback executes before the inputs are recreated on rerun.
    for key in ('client_search_name','client_search_tax','client_search_code'):
        st.session_state[key]=''

def client_search_fields():
    with st.form('client_search_form'):
        st.markdown('**PESQUISAR CLIENTE**')
        a,b,c=st.columns([2,1.5,1])
        name=a.text_input('NOME / RAZÃO SOCIAL',placeholder='NOME COMPLETO OU PARCIAL',key='client_search_name')
        document=b.text_input('CPF/CNPJ',placeholder='COM OU SEM PONTUAÇÃO',key='client_search_tax')
        code=c.text_input('CÓDIGO DO CLIENTE',placeholder='6 DÍGITOS',max_chars=6,key='client_search_code')
        a,b=st.columns(2)
        a.form_submit_button('PESQUISAR',type='primary')
        b.form_submit_button('LIMPAR FILTROS',on_click=clear_client_search)
    return name,document,code

# Edit an existing client in place: the ID and six-digit code never change.
CLIENT_EDIT_FIELDS=('name','tax','rg','address','phone','email','city','qualification',
                    'credit_limit','income','workplace','guarantee')
CLIENT_TYPES=('pessoa física','pessoa jurídica de direito privado')

def normalized_client_edit(row):
    result={}
    for field in CLIENT_EDIT_FIELDS:
        value=row.get(field)
        if field in ('credit_limit','income'):
            result[field]=None if value is None else dec(value)
        else:
            value=str(value or '').strip()
            result[field]=value if field in ('tax','phone','email','qualification') else value.upper()
    return result

def save_client_edit(person_id, original, submitted):
    import re
    before=normalized_client_edit(original)
    after=normalized_client_edit(submitted)
    if not all(after[k] for k in ('name','tax','address','city')):
        raise ValueError('PREENCHA NOME, CPF/CNPJ, ENDEREÇO E CIDADE/UF.')
    changes={field:after[field] for field in CLIENT_EDIT_FIELDS if before[field]!=after[field]}
    if 'tax' in changes or 'qualification' in changes:
        digits=re.sub(r'[^0-9]','',after['tax'])
        expected=11 if after['qualification']==CLIENT_TYPES[0] else 14
        if not re.fullmatch(r'[0-9./\-\s]+',after['tax']) or len(digits)!=expected:
            raise ValueError('INFORME CPF COM 11 DÍGITOS PARA PESSOA FÍSICA OU CNPJ COM 14 DÍGITOS PARA PESSOA JURÍDICA.')
    else:
        digits=re.sub(r'[^0-9]','',after['tax'])
    if any(after[k] is not None and after[k]<0 for k in ('credit_limit','income')):
        raise ValueError('LIMITE E RENDA NÃO PODEM SER NEGATIVOS.')
    if not changes:
        return False
    with db() as conn:
        # Serialize the duplicate check among simultaneous tax edits.
        if 'tax' in changes:
            conn.execute('SELECT pg_advisory_xact_lock(270602)')
        latest=conn.execute("SELECT * FROM people WHERE id=%s AND kind='cliente' FOR UPDATE",(person_id,)).fetchone()
        if latest is None:
            raise ValueError('CLIENTE NÃO LOCALIZADO. FECHE A EDIÇÃO E CONSULTE O CADASTRO NOVAMENTE.')
        current=normalized_client_edit(latest)
        if any(current[k]!=before[k] and current[k]!=after[k] for k in changes):
            raise ValueError('O CADASTRO FOI ALTERADO EM OUTRA SESSÃO. CANCELE E ABRA A EDIÇÃO NOVAMENTE.')
        if 'tax' in changes or 'qualification' in changes:
            final_tax=changes.get('tax',current['tax'])
            final_qual=changes.get('qualification',current['qualification'])
            digits=re.sub(r'[^0-9]','',final_tax)
            if len(digits)!=(11 if final_qual==CLIENT_TYPES[0] else 14):
                raise ValueError('CPF/CNPJ INCOMPATÍVEL COM O TIPO DE PESSOA. REABRA A EDIÇÃO.')
            if 'tax' in changes and digits!=re.sub(r'[^0-9]','',current['tax']):
                duplicate=conn.execute("SELECT id FROM people WHERE kind='cliente' AND id<>%s AND regexp_replace(tax, '[^0-9]', '', 'g')=%s LIMIT 1",(person_id,digits)).fetchone()
                if duplicate:
                    raise ValueError('ESTE CPF/CNPJ JÁ ESTÁ CADASTRADO PARA OUTRO CLIENTE.')
        # Only changed fields are written. Column names come from the fixed list;
        # all user values are parameters. Other modules and attachments are untouched.
        columns=[k for k in CLIENT_EDIT_FIELDS if k in changes]
        assignments=', '.join(k+'=%s' for k in columns)
        values=tuple(changes[k] for k in columns)+(person_id,)
        saved=conn.execute("UPDATE people SET "+assignments+" WHERE id=%s AND kind='cliente' RETURNING id",values).fetchone()
        if saved is None:
            raise ValueError('CLIENTE NÃO LOCALIZADO.')
    return True

def client_edit_form(person, original):
    pid=person['id']
    original=normalized_client_edit(original)
    st.subheader('EDITAR CADASTRO')
    st.caption(f"CÓDIGO DO CLIENTE: {person['client_code']} (NÃO ALTERÁVEL)")
    with st.form(f'edit_client_form_{pid}_{st.session_state.get("client_edit_revision",0)}'):
        a,b=st.columns(2)
        name=a.text_input('Nome / razão social',value=original['name'],key=f'edit_client_name_{pid}')
        tax=b.text_input('CPF/CNPJ',value=original['tax'],key=f'edit_client_tax_{pid}')
        rg=a.text_input('RG',value=original['rg'],key=f'edit_client_rg_{pid}')
        city=b.text_input('Cidade / UF',value=original['city'],key=f'edit_client_city_{pid}')
        phone=a.text_input('Telefone',value=original['phone'],key=f'edit_client_phone_{pid}')
        email=b.text_input('E-mail',value=original['email'],key=f'edit_client_email_{pid}')
        address=st.text_area('Endereço completo',value=original['address'],key=f'edit_client_address_{pid}')
        qualifications=list(CLIENT_TYPES)
        if original['qualification'] not in qualifications:
            qualifications.append(original['qualification'])
        qualification=st.radio('Tipo de pessoa',qualifications,index=qualifications.index(original['qualification']),horizontal=True,
                               format_func=lambda x:'PESSOA FÍSICA' if x==CLIENT_TYPES[0] else 'PESSOA JURÍDICA' if x==CLIENT_TYPES[1] else str(x).upper(),key=f'edit_client_type_{pid}')
        st.markdown('**INFORMAÇÕES FINANCEIRAS**')
        a,b=st.columns(2)
        limit=a.number_input('Limite (R$)',min_value=0.0,value=float(original['credit_limit']) if original['credit_limit'] is not None else None,step=100.0,format='%.2f',key=f'edit_client_limit_{pid}')
        income=b.number_input('Renda mensal (R$)',min_value=0.0,value=float(original['income']) if original['income'] is not None else None,step=100.0,format='%.2f',key=f'edit_client_income_{pid}')
        workplace=st.text_input('Local de trabalho',value=original['workplace'],key=f'edit_client_work_{pid}')
        guarantee=st.text_area('Garantia',value=original['guarantee'],key=f'edit_client_guarantee_{pid}')
        st.caption('OS CONTRATOS E ANEXOS CONTINUAM VINCULADOS. DOCUMENTOS JÁ ENVIADOS AO AUTENTIQUE NÃO SÃO ALTERADOS; NOVAS EMISSÕES USARÃO OS DADOS ATUALIZADOS.')
        a,b=st.columns(2)
        save=a.form_submit_button('SALVAR ALTERAÇÕES')
        cancel=b.form_submit_button('CANCELAR EDIÇÃO')
    if cancel:
        st.session_state.pop('client_edit',None)
        st.rerun()
    if save:
        values={'name':name,'tax':tax,'rg':rg,'address':address,'phone':phone,'email':email,'city':city,'qualification':qualification,
                'credit_limit':limit,'income':income,'workplace':workplace,'guarantee':guarantee}
        try:
            changed=save_client_edit(pid,original,values)
        except ValueError as exc:
            st.error(str(exc))
        except psycopg.Error:
            st.error('NÃO FOI POSSÍVEL SALVAR. VERIFIQUE A CONEXÃO E TENTE NOVAMENTE.')
        else:
            st.session_state.pop('client_edit',None)
            st.session_state['client_edit_notice']='CADASTRO ATUALIZADO COM SUCESSO!' if changed else 'NENHUMA ALTERAÇÃO NECESSÁRIA.'
            st.rerun()


# CONSULTA SCPC (BOA VISTA) — módulo independente, acessível após o login.
# Nenhuma chamada de crédito acontece ao digitar, navegar, abrir histórico ou gerar PDF.
SCPC_SCHEMA = """
CREATE TABLE IF NOT EXISTS ontera_scpc_consultas (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    person bigint NOT NULL REFERENCES people(id) ON DELETE CASCADE,
    cpf text NOT NULL CHECK (cpf ~ '^[0-9]{11}$'),
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    finished_at timestamptz,
    state text NOT NULL CHECK (state IN ('PENDENTE','CONCLUIDA','RECUSADA','INCERTA')),
    resultado jsonb,
    mensagem text,
    CHECK ((state='CONCLUIDA' AND resultado IS NOT NULL) OR
           (state<>'CONCLUIDA' AND resultado IS NULL))
);
CREATE INDEX IF NOT EXISTS ontera_scpc_person_history_idx
    ON ontera_scpc_consultas(person, created_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS ontera_scpc_cpf_recent_idx
    ON ontera_scpc_consultas(cpf, created_at DESC);
CREATE INDEX IF NOT EXISTS ontera_scpc_expires_idx
    ON ontera_scpc_consultas(expires_at);
"""
SCPC_URL='https://gateway.getbyte.co/api/v1/credito/boa-vista'
SCPC_PAGE='Consultas de crédito'


def scpc_retention_days():
    """Prazo operacional configurável. Use apenas o período autorizado e necessário."""
    raw=str(config('SCPC_RETENTION_DAYS') or '90').strip()
    try:
        days=int(raw)
    except ValueError:
        raise ValueError('CONFIGURE SCPC_RETENTION_DAYS COM UM PRAZO INTEIRO ENTRE 1 E 365 DIAS.') from None
    if not 1<=days<=365:
        raise ValueError('CONFIGURE SCPC_RETENTION_DAYS ENTRE 1 E 365 DIAS.')
    return days


def preparar_scpc():
    """Migração aditiva. Não interrompe os módulos existentes se o banco recusar."""
    now=datetime.now(ZoneInfo('UTC'))
    try:
        days=scpc_retention_days()
        last=st.session_state.get('_scpc_maintenance')
        if last and last[1]==days and now-last[0]<timedelta(hours=1):
            return True
        with db() as conn:
            conn.execute('SELECT pg_advisory_xact_lock(270611)')
            conn.execute(SCPC_SCHEMA)
            conn.execute("""DELETE FROM ontera_scpc_consultas
                WHERE expires_at<=now() OR created_at<=now()-(%s * interval '1 day')""",(days,))
        st.session_state['_scpc_maintenance']=(now,days)
        return True
    except (psycopg.Error,ValueError):
        st.session_state.pop('_scpc_maintenance',None)
        return False


def scpc_text(value, limit=500):
    if not isinstance(value,(str,int)):
        return None
    value=' '.join(str(value).split())[:limit]
    return value if value else None


def scpc_amount(value):
    """Valores desconhecidos nunca se tornam zero."""
    if value is None or isinstance(value,bool):
        return None
    try:
        number=Decimal(str(value))
        if not number.is_finite() or number<0 or number>Decimal('9999999999999999.99'):
            return None
        return str(number.quantize(Decimal('0.01'),rounding=ROUND_HALF_UP))
    except (ArithmeticError,ValueError,TypeError):
        return None


def scpc_count(value):
    if isinstance(value,int) and not isinstance(value,bool) and 0<=value<=10000000:
        return value
    return None


def normalizar_scpc(payload, cpf):
    """Conserva somente dados de restrições do Boa Vista necessários à análise."""
    if not isinstance(payload,dict) or not isinstance(payload.get('data'),dict):
        raise ValueError('RESPOSTA SCPC INVÁLIDA OU INCOMPLETA.')
    data=payload['data']
    for key in ('cpf','documento','document'):
        if data.get(key) is not None:
            try:
                returned=validar_cpf_getbyte(str(data[key]))
            except ValueError:
                raise ValueError('DOCUMENTO DA RESPOSTA SCPC NÃO CONFIRMADO.') from None
            if returned!=cpf:
                raise ValueError('DOCUMENTO DA RESPOSTA SCPC NÃO CONFERE.')
    bases=data.get('bases')
    base=bases.get('boa_vista') if isinstance(bases,dict) else None
    if not isinstance(base,dict):
        raise ValueError('A GETBYTE NÃO RETORNOU A BASE BOA VISTA.')
    situation=base.get('situacao')
    if situation not in ('consta','nada_consta','nao_informado'):
        situation='nao_informado'
    count=scpc_count(base.get('ocorrencias'))
    total=scpc_amount(base.get('valor_total'))
    if situation=='nada_consta' and (data.get('possui_restricao') is True or
            (count is not None and count>0) or (total is not None and Decimal(total)>0)):
        situation='nao_informado'
    details=data.get('ocorrencias')
    if not isinstance(details,list):
        details=base.get('detalhes')
    if not isinstance(details,list):
        details=base.get('ocorrencias') if isinstance(base.get('ocorrencias'),list) else []
    items=[]
    for item in details:
        if not isinstance(item,dict):
            continue
        if item.get('base') not in (None,'boa_vista'):
            continue
        fields={k:scpc_text(item.get(k)) for k in (
            'credor','contrato','tipo','data','data_ocorrencia','data_vencimento',
            'data_inclusao','data_disponibilizacao','cidade','uf')}
        fields['valor']=scpc_amount(item.get('valor'))
        if any(v is not None for v in fields.values()):
            items.append(fields)
    if situation=='nada_consta' and items:
        situation='nao_informado'
    return {'situacao':situation,'ocorrencias_total':count,'valor_total':total,'ocorrencias':items}


class ScpcConsultaErro(ValueError):
    def __init__(self,message,state='INCERTA'):
        super().__init__(message)
        self.state=state


def consultar_getbyte_scpc(cpf):
    import requests
    cpf=validar_cpf_getbyte(cpf)
    key=str(config('GETBYTE_API_KEY') or '').strip()
    if not key:
        raise ScpcConsultaErro('CHAVE GETBYTE NÃO CONFIGURADA.','RECUSADA')
    try:
        response=requests.post(SCPC_URL,
            headers={'Authorization':'Bearer '+key,'Accept':'application/json',
                     'Content-Type':'application/json','User-Agent':'ONTERA/3.6.13'},
            json={'cpf':cpf},timeout=(5,30),allow_redirects=False)
    except requests.RequestException:
        raise ScpcConsultaErro('NÃO FOI POSSÍVEL CONFIRMAR A CONSULTA. VERIFIQUE O CONSUMO NO PAINEL GETBYTE ANTES DE REPETIR.') from None
    errors={
        400:'CPF OU SOLICITAÇÃO RECUSADA PELA GETBYTE.',
        401:'CHAVE GETBYTE INVÁLIDA OU AUSENTE.',
        402:'SALDO GETBYTE INSUFICIENTE.',
        403:'SERVIÇO SCPC NÃO LIBERADO PARA SUA CONTA. SOLICITE ACESSO NA GETBYTE.',
        429:'LIMITE DE CONSULTAS ATINGIDO. VERIFIQUE O PAINEL GETBYTE.',
        503:'SERVIÇO SCPC TEMPORARIAMENTE INDISPONÍVEL.'
    }
    if response.status_code in errors:
        raise ScpcConsultaErro(errors[response.status_code],'RECUSADA')
    if response.status_code!=200:
        raise ScpcConsultaErro('CONSULTA NÃO CONFIRMADA. CONFIRA O CONSUMO NA GETBYTE ANTES DE REPETIR.')
    try:
        return normalizar_scpc(response.json(),cpf)
    except (ValueError,TypeError):
        raise ScpcConsultaErro('RESPOSTA SCPC NÃO CONFIRMADA. CONFIRA O CONSUMO NA GETBYTE ANTES DE REPETIR.') from None


def cpf_cliente_scpc(person):
    if person.get('qualification')!='pessoa física':
        raise ValueError('SCPC BOA VISTA DISPONÍVEL APENAS PARA PESSOA FÍSICA.')
    return validar_cpf_getbyte(str(person.get('tax') or ''))


def reservar_consulta_scpc(person_id, cpf, days):
    """Reserva persistente antes da chamada paga; bloqueio entre sessões por CPF."""
    with db() as conn:
        conn.execute('SELECT pg_advisory_xact_lock(270612,hashtext(%s))',(cpf,))
        person=conn.execute("""SELECT id,tax,qualification FROM people
            WHERE id=%s AND kind='cliente' FOR UPDATE""",(person_id,)).fetchone()
        if not person or cpf_cliente_scpc(person)!=cpf:
            raise ValueError('CADASTRO ALTERADO OU NÃO LOCALIZADO. SELECIONE NOVAMENTE.')
        recent=conn.execute("""SELECT id,state FROM ontera_scpc_consultas
            WHERE cpf=%s AND state IN ('PENDENTE','CONCLUIDA','INCERTA')
              AND created_at>now()-interval '1 hour'
            ORDER BY created_at DESC,id DESC LIMIT 1""",(cpf,)).fetchone()
        if recent:
            raise ValueError('JÁ EXISTE CONSULTA OU TENTATIVA PARA ESTE CPF NOS ÚLTIMOS 60 MINUTOS. CONSULTE O HISTÓRICO; SE A SITUAÇÃO ESTIVER INCERTA, VERIFIQUE O PAINEL GETBYTE.')
        row=conn.execute("""INSERT INTO ontera_scpc_consultas
            (person,cpf,expires_at,state) VALUES (%s,%s,now()+(%s * interval '1 day'),'PENDENTE')
            RETURNING id""",(person_id,cpf,days)).fetchone()
        return row['id']


def finalizar_consulta_scpc(cid, state, resultado=None, message=None):
    import json
    raw=json.dumps(resultado,ensure_ascii=False,allow_nan=False) if resultado is not None else None
    with db() as conn:
        updated=conn.execute("""UPDATE ontera_scpc_consultas SET
            state=%s,resultado=%s::jsonb,mensagem=%s,finished_at=now()
            WHERE id=%s AND state='PENDENTE' RETURNING id""",
            (state,raw,message,cid)).fetchone()
        if updated is None:
            raise ValueError('REGISTRO DA CONSULTA NÃO ESTÁ MAIS DISPONÍVEL.')


def executar_consulta_scpc(person_id, cpf):
    if not st.session_state.get('auth'):
        raise ValueError('ACESSO RESTRITO.')
    if not str(config('GETBYTE_API_KEY') or '').strip():
        raise ValueError('CONFIGURE GETBYTE_API_KEY.')
    cid=reservar_consulta_scpc(person_id,cpf,scpc_retention_days())
    try:
        result=consultar_getbyte_scpc(cpf)
    except ScpcConsultaErro as exc:
        try:
            finalizar_consulta_scpc(cid,exc.state,message=str(exc))
        except (psycopg.Error,ValueError):
            raise ValueError('NÃO FOI POSSÍVEL FINALIZAR O REGISTRO. VERIFIQUE O PAINEL GETBYTE ANTES DE REPETIR.') from None
        raise
    try:
        finalizar_consulta_scpc(cid,'CONCLUIDA',resultado=result)
    except (psycopg.Error,ValueError):
        raise ValueError('A API RESPONDEU, MAS O SALVAMENTO NÃO FOI CONFIRMADO. NÃO REPITA A CONSULTA; VERIFIQUE O HISTÓRICO E O PAINEL GETBYTE.') from None
    return cid


def scpc_date(value):
    if isinstance(value,datetime):
        return value.astimezone(ZoneInfo('America/Sao_Paulo')).strftime('%d/%m/%Y %H:%M')
    if not value:
        return 'NÃO INFORMADO'
    try:
        return date.fromisoformat(str(value)[:10]).strftime('%d/%m/%Y')
    except ValueError:
        return str(value)


def scpc_money(value):
    return 'NÃO INFORMADO' if value is None else 'R$ '+money(Decimal(value))


def scpc_label(result):
    return {'consta':'COM RESTRIÇÕES NO SCPC',
            'nada_consta':'NADA CONSTA NO SCPC',
            'nao_informado':'SCPC NÃO INFORMADO'}.get(result.get('situacao'),'SCPC NÃO INFORMADO')


def scpc_detalhes(result):
    rows=[]
    for item in result.get('ocorrencias',[]):
        rows.append({'CREDOR':item.get('credor') or 'NÃO INFORMADO',
                     'CONTRATO':item.get('contrato') or 'NÃO INFORMADO',
                     'TIPO':item.get('tipo') or 'NÃO INFORMADO',
                     'VALOR':scpc_money(item.get('valor')),
                     'DATA DA OCORRÊNCIA':scpc_date(item.get('data_ocorrencia') or item.get('data')),
                     'VENCIMENTO':scpc_date(item.get('data_vencimento')),
                     'INCLUSÃO':scpc_date(item.get('data_inclusao') or item.get('data_disponibilizacao')),
                     'LOCAL':' / '.join(v for v in (item.get('cidade'),item.get('uf')) if v) or 'NÃO INFORMADO'})
    return rows


def scpc_show_result(person, entry):
    result=entry['resultado']
    label=scpc_label(result)
    if result.get('situacao')=='consta':
        st.warning(label)
    elif result.get('situacao')=='nada_consta':
        st.success(label)
    else:
        st.warning('SCPC NÃO INFORMADO — NÃO INTERPRETE COMO AUSÊNCIA DE RESTRIÇÕES.')
    a,b=st.columns(2)
    count=result.get('ocorrencias_total')
    a.metric('OCORRÊNCIAS',str(count) if count is not None else 'NÃO INFORMADO')
    b.metric('VALOR INFORMADO',scpc_money(result.get('valor_total')))
    detail_rows=scpc_detalhes(result)
    if detail_rows:
        st.dataframe(upper_frame(pd.DataFrame(detail_rows)),hide_index=True,use_container_width=True)
    else:
        st.caption('A API NÃO FORNECEU DETALHES INDIVIDUAIS NESTA RESPOSTA.')
    st.caption('RESULTADO DO BOA VISTA NA DATA DA CONSULTA. NÃO ABRANGE SERASA, SCORE OU PROTESTOS.')
    # Apenas gera PDF do registro salvo. Nenhuma chamada à API.
    rows=detail_rows or [{'SITUAÇÃO':label,'OCORRÊNCIAS':str(count) if count is not None else 'NÃO INFORMADO',
                           'VALOR':scpc_money(result.get('valor_total'))}]
    try:
        pdf=relatorio_gerencial_pdf('Consulta SCPC — confidencial',rows,
            [('CLIENTE',person['name']),('CÓDIGO',person.get('client_code')),
             ('CPF',entry['cpf']),('CONSULTA',scpc_date(entry['created_at'])),('FONTE','GETBYTE / BOA VISTA')],
            [('SITUAÇÃO',label),('VALOR INFORMADO',scpc_money(result.get('valor_total')))],
            'USO RESTRITO À FINALIDADE DE CRÉDITO. RESULTADO HISTÓRICO, NÃO CERTIDÃO ATUAL. NÃO ABRANGE OUTROS BIRÔS.')
    except Exception:
        st.warning('NÃO FOI POSSÍVEL GERAR O PDF. O RESULTADO CONTINUA SALVO NO HISTÓRICO.')
    else:
        st.download_button('BAIXAR PDF SCPC',pdf,f'SCPC_{entry["id"]}.pdf',mime='application/pdf',key=f'scpc_pdf_{entry["id"]}')


def abrir_scpc(person_id):
    st.session_state.pop('client_edit',None)
    st.session_state.pop('client_new_open',None)
    limpar_metadados_cadastro_cliente()
    st.session_state['scpc_prefill_id']=person_id
    st.session_state.pop('scpc_notice',None)
    for key in ('scpc_name','scpc_tax','scpc_code','scpc_selected'):
        st.session_state.pop(key,None)
    st.session_state.nav_page=SCPC_PAGE
    st.rerun()


def scpc_clear_search():
    for key in ('scpc_name','scpc_tax','scpc_code','scpc_selected','scpc_prefill_id'):
        st.session_state.pop(key,None)


def consultas_credito_page(ready):
    st.title('CONSULTAS DE CRÉDITO')
    st.caption('BOA VISTA / SCPC • SOMENTE CPF • HISTÓRICO RESTRITO')
    if not ready:
        st.error('NÃO FOI POSSÍVEL INICIALIZAR O HISTÓRICO SCPC. VERIFIQUE AS PERMISSÕES DO BANCO E O PRAZO DE RETENÇÃO.')
        return
    days=scpc_retention_days()
    st.caption(f'RETENÇÃO CONFIGURADA: {days} DIAS. UTILIZE SOMENTE PARA FINALIDADE AUTORIZADA PELA GETBYTE.')
    prefill=st.session_state.pop('scpc_prefill_id',None)
    if prefill is not None:
        found=query("SELECT client_code FROM people WHERE id=%s AND kind='cliente'",(prefill,))
        if found:
            st.session_state['scpc_code']=str(found[0]['client_code'])
    notice=st.session_state.pop('scpc_notice',None)
    if notice:
        getattr(st,notice[0])(notice[1])
    with st.form('scpc_search'):
        a,b,c=st.columns([2,1.5,1])
        name=a.text_input('NOME DO CLIENTE',placeholder='NOME COMPLETO OU PARCIAL',key='scpc_name')
        tax=b.text_input('CPF',placeholder='COM OU SEM PONTUAÇÃO',key='scpc_tax')
        code=c.text_input('CÓDIGO DO CLIENTE',max_chars=6,key='scpc_code')
        a,b=st.columns(2)
        a.form_submit_button('PESQUISAR',type='primary')
        b.form_submit_button('LIMPAR FILTROS',on_click=scpc_clear_search)
    if not any(str(v or '').strip() for v in (name,tax,code)):
        st.info('INFORME O NOME, CPF OU CÓDIGO DE UM CLIENTE CADASTRADO.')
        return
    try:
        people=query("SELECT id,name,tax,client_code,qualification FROM people WHERE kind='cliente' ORDER BY name,id")
        clients=filter_client_records(people,name,tax,code)
    except ValueError as exc:
        st.warning(str(exc)); return
    if not clients:
        st.info('NENHUM CLIENTE LOCALIZADO.'); return
    if len(clients)==1:
        person=clients[0]
    else:
        options={p['id']:p for p in clients}
        pid=st.selectbox('SELECIONAR CLIENTE',list(options),index=None,
            format_func=lambda k:f"{options[k]['client_code']} — {options[k]['name']} — {options[k]['tax']}",
            key='scpc_selected')
        if pid not in options:
            return
        person=options[pid]
    st.subheader(f"{person['client_code']} — {person['name']}")
    st.caption('CPF/CNPJ: '+person['tax'])
    try:
        cpf=cpf_cliente_scpc(person)
    except ValueError as exc:
        st.info(str(exc)); return
    st.markdown('**NOVA CONSULTA SCPC**')
    st.caption('TARIFA DE TABELA: R$ 4,90 POR CONSULTA RESPONDIDA (INCLUSIVE NADA CONSTA). CONFIRA O PREÇO DA SUA CONTA.')
    configured=bool(str(config('GETBYTE_API_KEY') or '').strip())
    if not configured:
        st.warning('CHAVE GETBYTE NÃO CONFIGURADA.')
    # Form confirma o cliente/documento antes de disparar a consulta. Chave inclui CPF para
    # impedir que confirmação de um cadastro seja transportada a outro.
    form_key=f'scpc_request_{person["id"]}_{cpf}_{st.session_state.get("scpc_form_revision",0)}'
    with st.form(form_key,clear_on_submit=True):
        confirm=st.checkbox('CONFIRMO A FINALIDADE DE CRÉDITO AUTORIZADA, O ARMAZENAMENTO PERMITIDO E O CUSTO DESTA CONSULTA.')
        submitted=st.form_submit_button('CONSULTA SCPC',type='primary',disabled=not configured)
    if submitted:
        if not confirm:
            st.warning('CONFIRME A FINALIDADE, O ARMAZENAMENTO E A COBRANÇA PARA PROSSEGUIR.')
        else:
            try:
                with st.spinner('CONSULTANDO BOA VISTA / SCPC...'):
                    new_id=executar_consulta_scpc(person['id'],cpf)
                st.session_state['scpc_notice']=('success','CONSULTA SCPC REALIZADA E REGISTRADA NO HISTÓRICO.')
                st.session_state['scpc_latest_id']=new_id
            except ValueError as exc:
                st.session_state['scpc_notice']=('warning',str(exc))
            except psycopg.Error:
                st.session_state['scpc_notice']=('error','FALHA NA CONEXÃO COM O BANCO. VERIFIQUE O HISTÓRICO ANTES DE TENTAR NOVAMENTE.')
            st.session_state['scpc_form_revision']=st.session_state.get('scpc_form_revision',0)+1
            st.rerun()
    st.divider()
    st.subheader('HISTÓRICO DE CONSULTAS')
    history=query("""SELECT id,created_at,expires_at,state,resultado->>'situacao' AS situacao
        FROM ontera_scpc_consultas
        WHERE person=%s AND cpf=%s AND expires_at>now() AND created_at>now()-(%s * interval '1 day')
        ORDER BY created_at DESC,id DESC""",(person['id'],cpf,days))
    if not history:
        st.info('NENHUMA CONSULTA REGISTRADA PARA ESTE CLIENTE E CPF.')
        return
    st.caption(f'{len(history)} REGISTRO(S). ABRIR O HISTÓRICO NÃO CONSOME A API. OS RESULTADOS REFLETEM A DATA DA CONSULTA.')
    labels={}
    for record in history:
        if record['state']=='CONCLUIDA':
            title=scpc_label({'situacao':record['situacao']})
        else:
            title={'PENDENTE':'CONSULTA NÃO FINALIZADA','RECUSADA':'CONSULTA RECUSADA',
                   'INCERTA':'CONSULTA NÃO CONFIRMADA'}.get(record['state'],'NÃO CONFIRMADA')
        labels[record['id']]=f"{scpc_date(record['created_at'])} — {title}"
    latest_id=st.session_state.pop('scpc_latest_id',None)
    ids=list(labels)
    selected=st.selectbox('SELECIONAR CONSULTA DO HISTÓRICO',ids,
        index=ids.index(latest_id) if latest_id in ids else 0,format_func=lambda k:labels[k],
        key=f'scpc_history_{person["id"]}_{cpf}_{st.session_state.get("scpc_form_revision",0)}')
    entries=query("""SELECT id,cpf,created_at,expires_at,state,resultado,mensagem
        FROM ontera_scpc_consultas WHERE id=%s AND person=%s AND cpf=%s
            AND expires_at>now() AND created_at>now()-(%s * interval '1 day')""",
        (selected,person['id'],cpf,days))
    if not entries:
        st.info('REGISTRO INDISPONÍVEL. ATUALIZE A PÁGINA.'); return
    entry=entries[0]
    with st.container(border=True):
        st.caption('CONSULTADO EM: '+scpc_date(entry['created_at']))
        if entry['state']=='CONCLUIDA':
            scpc_show_result(person,entry)
        else:
            st.warning(entry['mensagem'] or 'RESULTADO NÃO GRAVADO. VERIFIQUE O PAINEL DA GETBYTE ANTES DE REPETIR.')
        st.caption('EXPIRA EM: '+scpc_date(entry['expires_at']))
        # Preserve the latest hour's anti-duplicate reservation.
        recent=entry['created_at']>datetime.now(ZoneInfo('UTC'))-timedelta(hours=1)
        if not recent and st.checkbox('CONFIRMAR EXCLUSÃO DESTE REGISTRO',key=f'scpc_delete_confirm_{entry["id"]}'):
            if st.button('EXCLUIR CONSULTA DO HISTÓRICO',key=f'scpc_delete_{entry["id"]}'):
                query('DELETE FROM ontera_scpc_consultas WHERE id=%s AND person=%s AND cpf=%s AND created_at<=now()-interval \'1 hour\'',(entry['id'],person['id'],cpf))
                st.session_state['scpc_form_revision']=st.session_state.get('scpc_form_revision',0)+1
                st.rerun()


scpc_ready=preparar_scpc()
st.sidebar.title('Sistema • V3.6.13 WEB')
st.sidebar.caption('GESTÃO DE EMPRÉSTIMOS')
pages=['Dashboard','Clientes','Credores','Empréstimos','Consultar contratos','Financeiro','Controle de caixa','Relatórios','Assinaturas','Renegociações',SCPC_PAGE]
icons=['▦','♙','◆','＋','⌕','＄','▣','▤','✎','↔','⌕']
if 'nav_page' not in st.session_state: st.session_state.nav_page=pages[0]
for label,icon in zip(pages,icons):
    if st.sidebar.button(icon+'  '+label.upper(),key='nav_'+label,type='primary' if st.session_state.nav_page==label else 'secondary',use_container_width=True):
        
        # Entering the module always returns to the customer list.
        limpar_metadados_cadastro_cliente()
        st.session_state.pop('client_new_open',None)
        if label!='Clientes':
            st.session_state.pop('client_edit',None)
        if label=='Empréstimos':
            st.session_state['loan_reset_pending']=True
            st.session_state.pop('contract_saved',None)
        st.session_state.nav_page=label; st.rerun()
page=st.session_state.nav_page
if st.sidebar.button('Sair'): st.session_state.clear(); st.rerun()
if page not in ('Assinaturas','Renegociações'): refresh_pending_agreements()
if page=='Dashboard':
    st.title('Dashboard financeiro'); data=rows(); cols=st.columns(4)
    for col,label,val in zip(cols,['Capital emprestado','Recebido','Saldo a receber','Vencido'],[sum(x['capital'] for x in data if not x.get('is_agreement')),sum(x['pago'] for x in data),sum(x['saldo'] for x in data),sum(x['saldo'] for x in data if x['due']<today_br())]): col.metric(label,'R$ '+money(val))
    st.metric('Juros contratuais projetados (brutos)','R$ '+money(sum(x['interest'] for x in data)))
    if data: st.dataframe(upper_frame(pd.DataFrame([dict(x,situacao=status(x)) for x in data])),hide_index=True)
elif page in ['Clientes','Credores']:
    kind='cliente' if page=='Clientes' else 'credor'; st.title(page)
    if st.session_state.pop('person_saved',False): st.success('Cadastro salvo com sucesso!')
    notice=st.session_state.pop('client_edit_notice',None)
    if notice: st.success(notice)
    if kind=='cliente' and not st.session_state.get('client_new_open',False):
        if st.button('NOVO CADASTRO',key='open_new_client',type='primary'):
            st.session_state['client_new_open']=True
            st.session_state.person_revision=st.session_state.get('person_revision',0)+1
            st.rerun()
    if kind!='cliente' or st.session_state.get('client_new_open',False):
        revision=str(st.session_state.get('person_revision',0))
        prefix='new_client_'+revision
        # O cadastro de clientes usa widgets fora de st.form para permitir
        # on_change no CEP sem perder dados já digitados. O formulário de credores é mantido.
        with (st.container() if kind=='cliente' else st.form('person_'+kind+'_'+revision)):
            st.subheader('Novo cadastro')
            if kind=='cliente':
                qual=st.radio('Tipo de pessoa',['pessoa física','pessoa jurídica de direito privado'],horizontal=True,format_func=lambda x:'PESSOA FÍSICA' if x=='pessoa física' else 'PESSOA JURÍDICA',key=prefix+'_qual',on_change=limpar_nome_automatico_cpf,args=(prefix,))
                tax_col,lookup_col=st.columns([3,1],vertical_alignment='bottom')
                tax=tax_col.text_input('CPF/CNPJ',key=prefix+'_tax',on_change=limpar_nome_automatico_cpf,args=(prefix,))
                if qual=='pessoa física':
                    configured=bool(str(config('GETBYTE_API_KEY') or '').strip())
                    lookup_col.button('CONSULTAR CPF',key=prefix+'_cpf_consultar',on_click=preencher_nome_getbyte,args=(prefix,),disabled=not configured,
                                      help='CONSULTA CADASTRAL COBRADA PELA GETBYTE. USE APENAS PARA O CLIENTE EM CADASTRAMENTO.')
                    if configured:
                        st.caption('CONSULTA OPCIONAL, COBRADA PELA GETBYTE. O NOME SERÁ PREENCHIDO AUTOMATICAMENTE, E PODE SER EDITADO.')
                    else:
                        st.caption('CONSULTA CPF NÃO CONFIGURADA. PREENCHA O NOME MANUALMENTE.')
                    st.caption('PARA CONSULTAR O SCPC, USE CADASTRAR E CONSULTAR SCPC AO FINAL DO FORMULÁRIO.')
                cpf_notice=st.session_state.get(prefix+'_cpf_status')
                if cpf_notice:
                    getattr(st,cpf_notice[0])(cpf_notice[1])
                name=st.text_input('Nome / razão social',key=prefix+'_name')
                a,b=st.columns(2)
                rg=a.text_input('RG',key=prefix+'_rg')
                phone=b.text_input('Telefone',key=prefix+'_phone')
                email=st.text_input('E-mail',key=prefix+'_email')
                endereco_fields=campos_endereco_novo_cliente(prefix)
                # A validação de CEP só é impeditiva no momento de cadastrar.
                try: address,city=montar_endereco_cliente(*endereco_fields)
                except ValueError: address=city=''
            else:
                a,b=st.columns(2)
                name=a.text_input('Nome / razão social'); tax=b.text_input('CPF/CNPJ'); rg=a.text_input('RG'); city=b.text_input('Cidade / UF'); phone=a.text_input('Telefone'); email=b.text_input('E-mail'); address=st.text_area('Endereço completo'); qual=st.radio('Tipo de pessoa',['pessoa física','pessoa jurídica de direito privado'],horizontal=True,format_func=lambda x:'PESSOA FÍSICA' if x=='pessoa física' else 'PESSOA JURÍDICA')
            files=[]
            limit=income=workplace=guarantee=None
            if kind=='cliente':
                st.subheader('Informações financeiras')
                a,b=st.columns(2); limit=a.number_input('Limite (R$)',min_value=0.0,value=None,step=100.0,key=prefix+'_limit'); income=b.number_input('Renda mensal (R$)',min_value=0.0,value=None,step=100.0,key=prefix+'_income')
                workplace=st.text_input('Local de trabalho',key=prefix+'_workplace'); guarantee=st.text_area('Garantia',key=prefix+'_guarantee')
                files=attachment_inputs('new_'+revision)
                save_col,cancel_col=st.columns(2)
                save_new=save_col.button('CADASTRAR',type='primary',key=prefix+'_save')
                cancel_new=cancel_col.button('CANCELAR',key=prefix+'_cancel')
                save_scpc=False
                if qual=='pessoa física':
                    save_scpc=st.button('CADASTRAR E CONSULTAR SCPC',key=prefix+'_save_scpc',disabled=not scpc_ready,
                                        help='SALVA O CADASTRO E ABRE A CONSULTA SCPC. A COBRANÇA SÓ OCORRE APÓS CONFIRMAÇÃO.')
                    save_new=save_new or save_scpc
            else:
                save_new=st.form_submit_button('Cadastrar')
                cancel_new=False
                save_scpc=False
            if cancel_new:
                limpar_metadados_cadastro_cliente()
                st.session_state.pop('client_new_open',None)
                st.session_state.person_revision=st.session_state.get('person_revision',0)+1
                st.rerun()
            if save_new:
                if save_scpc:
                    try: validar_cpf_getbyte(tax)
                    except ValueError as exc: st.error(str(exc)); st.stop()
                if kind=='cliente':
                    try: cep_digits(endereco_fields[0])
                    except ValueError as exc: st.error(str(exc)); st.stop()
                if not all([name.strip(),tax.strip(),address.strip(),city.strip()]): st.error('Preencha os campos essenciais.')
                else:
                    try: validate_files(files)
                    except ValueError as e: st.error(str(e)); st.stop()
                    with db() as conn:
                        person_id=conn.execute('INSERT INTO people(kind,name,tax,rg,address,phone,email,city,qualification,credit_limit,income,workplace,guarantee) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id',(kind,name.upper(),tax,rg.upper(),address.upper(),phone,email,city.upper(),qual,limit,income,workplace.upper() if workplace else workplace,guarantee.upper() if guarantee else guarantee)).fetchone()['id']
                        if kind=='cliente':
                            conn.execute("UPDATE people SET client_code=nextval('client_code_seq') WHERE id=%s",(person_id,))
                        save_files(conn,person_id,files)
                    if kind=='cliente':
                        limpar_metadados_cadastro_cliente()
                        st.session_state.pop('client_new_open',None)
                    st.session_state.person_revision=st.session_state.get('person_revision',0)+1
                    if save_scpc:
                        abrir_scpc(person_id)
                    st.session_state.person_saved=True; st.rerun()
    st.subheader('Cadastros existentes')
    if kind=='cliente':
        client_filters=client_search_fields()
    people=query('SELECT * FROM people WHERE kind=%s ORDER BY name',(kind,))
    if kind=='cliente':
        try:
            people=filter_client_records(people,*client_filters)
        except ValueError as exc:
            st.warning(str(exc))
            people=[]
        else:
            st.caption(f'{len(people)} CLIENTE(S) ENCONTRADO(S)')
            if not people:
                st.info('NENHUM CLIENTE ENCONTRADO COM OS FILTROS INFORMADOS.')
        active=st.session_state.get('client_edit') or {}
        if active and not any(p['id']==active.get('id') for p in people):
            st.session_state.pop('client_edit',None)
    for person in people:
        with st.expander(f"{person['client_code']} — {person['name']} — {person['tax']}" if kind=='cliente' else f"{person['name']} — {person['tax']}"):
            st.write('**Endereço:**',person['address']); st.write('**Cidade / UF:**',person['city']); st.write('**RG:**',person['rg']); st.write('**Telefone:**',person['phone'] or 'Não informado'); st.write('**E-mail:**',person['email'] or 'Não informado')
            if kind=='cliente':
                active=st.session_state.get('client_edit') or {}
                if active.get('id')==person['id']:
                    client_edit_form(person,active['original'])
                else:
                    if st.button('EDITAR CADASTRO',key=f"edit_client_{person['id']}"):
                        st.session_state['client_edit']={'id':person['id'],'original':dict(person)}
                        st.session_state['client_edit_revision']=st.session_state.get('client_edit_revision',0)+1
                        st.rerun()
                    with st.form('credit_'+str(person['id'])):
                        a,b=st.columns(2); lim=a.number_input('Limite (R$)',min_value=0.0,value=float(person['credit_limit']) if person['credit_limit'] is not None else None); inc=b.number_input('Renda mensal (R$)',min_value=0.0,value=float(person['income']) if person['income'] is not None else None)
                        work=st.text_input('Local de trabalho',value=person['workplace'] or ''); guar=st.text_area('Garantia',value=person['guarantee'] or '')
                        if st.form_submit_button('Atualizar informações financeiras'):
                            query('UPDATE people SET credit_limit=%s,income=%s,workplace=%s,guarantee=%s WHERE id=%s',(lim,inc,work.upper(),guar.upper(),person['id'])); st.session_state.person_saved=True; st.rerun()
                if person.get('qualification')=='pessoa física':
                    if st.button('CONSULTA SCPC',key=f"scpc_client_{person['id']}",disabled=not scpc_ready,
                                 help='ABRIR CONSULTAS DE CRÉDITO DESTE CLIENTE.'):
                        abrir_scpc(person['id'])
                attachments=query('SELECT id,category,filename,mime FROM client_attachments WHERE person=%s ORDER BY id',(person['id'],))
                st.markdown('**DOCUMENTOS E SELFIES**')
                for att in attachments:
                    if att['category']!=ANALYSIS_ATTACHMENT_CATEGORY:
                        show_client_attachment(person['id'],att)
                st.markdown('**RELATÓRIOS DE ANÁLISE**')
                report_attachments=[att for att in attachments if att['category']==ANALYSIS_ATTACHMENT_CATEGORY]
                if not report_attachments:
                    st.caption('NENHUM RELATÓRIO DE ANÁLISE ANEXADO.')
                for att in report_attachments:
                    show_client_attachment(person['id'],att)
                with st.form('attachments_'+str(person['id'])):
                    extra=attachment_inputs('existing_'+str(person['id'])+'_'+str(st.session_state.get('attachment_rev',0)))
                    if st.form_submit_button('SALVAR ANEXOS'):
                        try: validate_files(extra)
                        except ValueError as e: st.error(str(e)); st.stop()
                        with db() as conn: save_files(conn,person['id'],extra)
                        st.session_state.attachment_rev=st.session_state.get('attachment_rev',0)+1; st.rerun()
                if st.checkbox('CONFIRMO A EXCLUSÃO DEFINITIVA DO CLIENTE E DOS ANEXOS',key=f"confirm_person_{person['id']}"):
                    if st.button('EXCLUIR CLIENTE',key=f"delete_person_{person['id']}"):
                        with db() as conn:
                            conn.execute('SELECT id FROM people WHERE id=%s FOR UPDATE',(person['id'],))
                            if conn.execute('SELECT id FROM loans WHERE client=%s OR creditor=%s LIMIT 1',(person['id'],person['id'])).fetchone():
                                st.error('EXISTEM CONTRATOS VINCULADOS. EXCLUA-OS PRIMEIRO.'); st.stop()
                            conn.execute('DELETE FROM client_attachments WHERE person=%s',(person['id'],))
                            conn.execute("DELETE FROM people WHERE id=%s AND kind='cliente'",(person['id'],))
                        st.rerun()
elif page==SCPC_PAGE:
    consultas_credito_page(scpc_ready)
elif page=='Empréstimos':
    st.title(page)
    if st.session_state.pop('loan_reset_pending',False):
        clear_loan_form(include_search=True)
    saved=st.session_state.pop('contract_saved',None)
    if saved:
        st.success(f'CONTRATO {saved} CRIADO COM SUCESSO! ACESSE CONSULTAR CONTRATOS PARA EMITIR DOCUMENTOS E SOLICITAR ASSINATURA.')
    p=select_debtor('loan')
    if p is None: st.stop()
    # Preserve the prior guard against ambiguous or malformed documents, even
    # when the client was located by name instead of entering the document.
    document=str(p.get('tax') or '').strip()
    try:
        if not document: raise ValueError('DOCUMENTO AUSENTE')
        filter_debtor_records([],document=document)
    except ValueError:
        st.warning('CPF/CNPJ DO CLIENTE INVÁLIDO. CORRIJA O CADASTRO ANTES DE EMITIR O EMPRÉSTIMO.'); st.stop()
    document_matches=query("SELECT id,credit_limit FROM people WHERE kind='cliente' AND regexp_replace(tax, '[^0-9]', '', 'g')=regexp_replace(%s, '[^0-9]', '', 'g')",(document,))
    if len(document_matches)!=1 or document_matches[0]['id']!=p['id']:
        st.warning('CLIENTE NÃO LOCALIZADO OU CPF/CNPJ DUPLICADO. CONFIRA O CADASTRO.'); st.stop()
    creditors=query("SELECT * FROM people WHERE kind='credor'")
    if not creditors: st.warning('CADASTRE UM CREDOR PRIMEIRO.'); st.stop()
    c=st.selectbox('CREDOR',creditors,format_func=lambda x:x['name'].upper(),index=None,key='loan_form_creditor')
    credit_limit=document_matches[0].get('credit_limit')
    principal=st.number_input('CAPITAL EMPRESTADO (R$)',min_value=0.01,value=None,step=0.01,format='%.2f',key='loan_form_principal',on_change=reset_loan_limit_ack)
    limit_confirmed=mostrar_aviso_limite(p['id'],principal,credit_limit)
    financed=st.number_input('TOTAL FINANCIADO (R$)',min_value=0.01,value=None,step=0.01,format='%.2f',key='loan_form_financed')
    n=st.number_input('QUANTIDADE DE PARCELAS',min_value=1,max_value=360,value=None,step=1,key='loan_form_n')
    issued=st.date_input('EMISSÃO/LIBERAÇÃO',value=None,format='DD/MM/YYYY',key='loan_form_issued')
    penalty=st.number_input('MULTA DE REFERÊNCIA (%)',min_value=0.0,value=None,key='loan_form_penalty')
    mora=st.number_input('MORA MENSAL DE REFERÊNCIA (%)',min_value=0.0,value=None,key='loan_form_mora')
    mode='Única'
    st.caption('NOTA PROMISSÓRIA ÚNICA — TOTAL FINANCIADO, PRIMEIRO VENCIMENTO.')
    method='Manual'; freq='Personalizada'
    if any(x is None for x in (c,principal,financed,n,issued)):
        st.info('PREENCHA CREDOR, CAPITAL, TOTAL FINANCIADO, QUANTIDADE E DATA DE EMISSÃO.')
        st.stop()
    penalty=penalty if penalty is not None else 0.0
    mora=mora if mora is not None else 0.0
    rate=dec((dec(financed)-dec(principal))*100/dec(principal))
    st.caption('JUROS TOTAIS SOBRE O CAPITAL: '+str(rate)+'%')
    st.subheader('PREENCHIMENTO MANUAL DAS PARCELAS')
    revision=st.session_state.get('plan_revision',0)
    rows=[]
    for i in range(1,n+1):
        cols=st.columns([1,3,3]); cols[0].write(f'PARCELA {i:02d}')
        d=cols[1].date_input('VENCIMENTO',value=None,format='DD/MM/YYYY',key=f'manual_due_{p["id"]}_{revision}_{i}')
        v=cols[2].number_input('VALOR (R$)',min_value=0.0,value=None,step=0.01,format='%.2f',key=f'manual_value_{p["id"]}_{revision}_{i}')
        rows.append((i,d,dec(v if v is not None else 0)))
    total=sum((v for _,_,v in rows),Decimal(0)); target=dec(financed); capital=dec(principal)
    st.write('TOTAL FINANCIADO: R$ '+money(target))
    st.write('SOMA DAS PARCELAS: R$ '+money(total))
    st.write('DIFERENÇA: R$ '+money(target-total))
    plan=[]; plan_error=None
    if target<capital: plan_error='TOTAL FINANCIADO NÃO PODE SER MENOR QUE O CAPITAL.'
    elif total!=target: plan_error='A SOMA DAS PARCELAS DEVE SER IGUAL AO TOTAL FINANCIADO.'
    elif any(d is None or d<issued or v<=0 for _,d,v in rows): plan_error='PREENCHA TODOS OS VENCIMENTOS E VALORES POSITIVOS. VENCIMENTOS NÃO PODEM ANTECEDER A EMISSÃO.'
    else:
        # Allocate principal proportionally using cumulative rounding to preserve exact cents.
        cumulative=Decimal(0); allocated=Decimal(0)
        for i,d,v in rows:
            cumulative+=v
            next_allocated=dec(capital*cumulative/target)
            a=next_allocated-allocated; allocated=next_allocated
            plan.append((i,d,a,v-a))
        st.success('VALORES CONFERIDOS.')
    if plan_error: st.error(plan_error)
    overdue=query("SELECT * FROM ("+VIEW+" WHERE regexp_replace(p.tax, '[^0-9]', '', 'g')=regexp_replace(%s, '[^0-9]', '', 'g')) AS debt WHERE due<%s AND saldo>0",(p['tax'],today_br()))
    if overdue: st.error('EMPRÉSTIMO BLOQUEADO: CLIENTE POSSUI DÉBITOS VENCIDOS. SALDO VENCIDO: R$ '+money(sum(x['saldo'] for x in overdue)))
    if st.button('Efetivar empréstimo',disabled=bool(overdue) or bool(plan_error) or not limit_confirmed):
        if plan_error: st.error(plan_error)
        elif not limit_confirmed or not loan_limit_acknowledged(p['id'],principal,credit_limit):
            st.warning('CONFIRME O AVISO DE LIMITE ANTES DE EFETIVAR O EMPRÉSTIMO.')
        elif overdue:
            st.error('EMPRÉSTIMO BLOQUEADO: CLIENTE POSSUI DÉBITOS VENCIDOS.')
        else:
            with db() as conn:
                latest=conn.execute("SELECT id,tax,credit_limit FROM people WHERE id=%s AND kind='cliente' FOR UPDATE",(p['id'],)).fetchone()
                import re
                if not latest or re.sub(r'[^0-9]','',str(latest['tax'] or ''))!=re.sub(r'[^0-9]','',p['tax']):
                    st.error('CADASTRO ALTERADO OU NÃO LOCALIZADO. PESQUISE O CLIENTE NOVAMENTE.'); st.stop()
                # Revalidar o limite real na transação: alterações em outro acesso não são ignoradas.
                if not loan_limit_acknowledged(p['id'],principal,latest['credit_limit']):
                    reset_loan_limit_ack()
                    st.rerun()
                if conn.execute("SELECT 1 FROM ("+VIEW+" WHERE regexp_replace(p.tax, '[^0-9]', '', 'g')=regexp_replace(%s, '[^0-9]', '', 'g')) AS debt WHERE due<%s AND saldo>0 LIMIT 1",(p['tax'],today_br())).fetchone():
                    st.error('EMPRÉSTIMO BLOQUEADO: CLIENTE POSSUI DÉBITOS VENCIDOS.'); st.stop()
                code=secrets.randbelow(900000)+100000
                while conn.execute('SELECT id FROM loans WHERE id=%s',(code,)).fetchone(): code=secrets.randbelow(900000)+100000
                conn.execute('INSERT INTO loans VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',(code,p['id'],c['id'],dec(principal),rate,method,freq,issued,mode,penalty,mora))
                for i,d,a,b in plan: conn.execute('INSERT INTO installments(loan,number,due,capital,interest) VALUES (%s,%s,%s,%s,%s)',(code,i,d,a,b))
            reset_loan_limit_ack()
            st.session_state['loan_reset_pending']=True
            st.session_state['contract_saved']=code
            st.session_state['plan_revision']=st.session_state.get('plan_revision',0)+1
            st.rerun()
elif page=='Consultar contratos':
    st.title('Consultar contratos')
    if st.session_state.pop('deleted_contract_notice',False): st.success('CONTRATO EXCLUÍDO DEFINITIVAMENTE DO ONTERA.')
    st.caption('Localize contratos cadastrados e consulte parcelas e documentos.')
    debtor=select_debtor('consult')
    if debtor is None: st.stop()
    ls=query("SELECT l.*, p.name AS cliente,p.tax AS cpf,c.name AS credor, "+AGREEMENT_FIELDS+" FROM loans l JOIN people p ON p.id=l.client JOIN people c ON c.id=l.creditor "+AGREEMENT_JOINS+" WHERE l.client=%s ORDER BY l.issued DESC,l.id DESC",(debtor['id'],))
    st.caption(f'{len(ls)} contrato(s) encontrado(s)')
    for l in ls:
        selected=l['id']
        with st.expander(f"Contrato {selected} — {l['cliente']} — {l['issued'].strftime('%d/%m/%Y')}",expanded=len(ls)==1):
            st.write('**Credor:**',l['credor'])
            data=query(VIEW+' WHERE i.loan=%s ORDER BY i.number',(selected,))
            if l.get('agreement_state') and l['agreement_state']!='ATIVADA':
                st.info(f"ACORDO DO CONTRATO {l['source_loan']} — {RENEG_LABELS[l['agreement_state']]} — NÃO COMPÕE O SALDO EM ABERTO.")
                data=[dict(x,pago=Decimal(0),saldo=Decimal(0)) for x in query('SELECT * FROM installments WHERE loan=%s ORDER BY number',(selected,))]
            if l.get('replacement_id'): st.info(f"CONTRATO RENEGOCIADO — NOVO ACORDO {l['replacement_id']}")
            cols=st.columns(3)
            for col,label,val in zip(cols,['Valor contratado','Recebido','Saldo a receber'],[sum(x['capital']+x['interest'] for x in data),sum(x['pago'] for x in data),sum(x['saldo'] for x in data)]): col.metric(label,'R$ '+money(val))
            st.dataframe(pd.DataFrame([{'Parcela':x['number'],'Vencimento':x['due'].strftime('%d/%m/%Y'),'Valor':'R$ '+money(x['capital']+x['interest']),'Saldo':'R$ '+money(x['saldo']),'Situação':RENEG_LABELS[l['agreement_state']] if l.get('agreement_state') and l['agreement_state']!='ATIVADA' else status(x)} for x in data]),hide_index=True)
            emit_documents(l)
            if l.get('agreement_state') or l.get('replacement_id'):
                st.caption('CONTRATOS VINCULADOS A RENEGOCIAÇÃO NÃO PODEM SER EXCLUÍDOS. CONSULTE O HISTÓRICO NO MÓDULO RENEGOCIAÇÕES.')
                continue
            st.warning('A EXCLUSÃO REMOVE DEFINITIVAMENTE OS REGISTROS LOCAIS DO CONTRATO, INCLUSIVE PAGAMENTOS, ESTORNOS E ASSINATURAS. NÃO CANCELA DOCUMENTOS NO AUTENTIQUE. PRESERVE OS REGISTROS DE GUARDA OBRIGATÓRIA.')
            if st.checkbox('CONFIRMO A EXCLUSÃO DEFINITIVA',key=f'confirm_loan_{selected}'):
                if st.button('EXCLUIR CONTRATO',key=f'delete_loan_{selected}'):
                    try:
                        with st.spinner('⌛ EXCLUINDO CONTRATO...'):
                            with db() as conn:
                                conn.execute('SELECT id FROM loans WHERE id=%s FOR UPDATE',(selected,))
                                if conn.execute('SELECT new_loan FROM renegotiations WHERE source_loan=%s OR new_loan=%s LIMIT 1',(selected,selected)).fetchone():
                                    st.error('CONTRATO VINCULADO A RENEGOCIAÇÃO. EXCLUSÃO BLOQUEADA.'); st.stop()
                                sig=conn.execute('SELECT state FROM signature_requests WHERE loan=%s FOR UPDATE',(selected,)).fetchone()
                                if sig and sig['state']=='ENVIANDO':
                                    st.warning('AGUARDE A CONCLUSÃO DO ENVIO AO AUTENTIQUE ANTES DE EXCLUIR.'); st.stop()
                                conn.execute('SELECT id FROM installments WHERE loan=%s ORDER BY id FOR UPDATE',(selected,))
                                conn.execute('DELETE FROM signature_requests WHERE loan=%s',(selected,))
                                conn.execute('DELETE FROM payments WHERE installment IN (SELECT id FROM installments WHERE loan=%s)',(selected,))
                                conn.execute('DELETE FROM installments WHERE loan=%s',(selected,))
                                conn.execute('DELETE FROM loans WHERE id=%s',(selected,))
                    except Exception:
                        st.error('NÃO FOI POSSÍVEL EXCLUIR O CONTRATO. A OPERAÇÃO NÃO FOI CONFIRMADA.'); st.stop()
                    if st.session_state.get('contract_saved')==selected: st.session_state.pop('contract_saved',None)
                    st.session_state['deleted_contract_notice']=True
                    st.rerun()
    if not ls: st.info('NENHUM CONTRATO ENCONTRADO PARA ESTE CLIENTE.')
elif page=='Renegociações':
    renegotiations_page()
elif page=='Assinaturas':
    signatures_page()
elif page=='Financeiro':
    st.title(page)
    debtor=select_debtor('finance')
    if debtor is None: st.stop()
    data=query(VIEW+" WHERE l.client=%s ORDER BY i.due,i.id",(debtor['id'],))
    pending=[x for x in data if x['saldo']>0]
    st.metric('SALDO EM ABERTO','R$ '+money(sum(x['saldo'] for x in pending)))
    if pending: st.dataframe(pd.DataFrame([{'CONTRATO':x['loan'],'CLIENTE':x['cliente'].upper(),'PARCELA':x['number'],'VENCIMENTO':x['due'].strftime('%d/%m/%Y'),'SALDO':'R$ '+money(x['saldo']),'SITUAÇÃO':status(x).upper()} for x in pending]),hide_index=True)
    else: st.info('NENHUM DÉBITO EM ABERTO PARA ESTE CLIENTE.')
    if st.session_state.pop('payment_saved',False): st.success('BAIXA REGISTRADA COM SUCESSO.')
    if pending:
        r=st.selectbox('Parcela',pending,format_func=lambda x:f"{x['loan']} / {x['number']} - {x['cliente']} - R$ {money(x['saldo'])}")
        key=f"pay_{r['id']}_{st.session_state.get('pay_revision',0)}"
        with st.container(border=True):
            dt=st.date_input('Data do pagamento',format='DD/MM/YYYY',key=key+'_date')
            a1,a2=st.columns(2)
            a1.metric('Valor original da parcela','R$ '+money(r['capital']+r['interest']))
            a2.metric('Saldo atual antes dos novos encargos','R$ '+money(r['saldo']))
            a1,a2=st.columns(2)
            charges=a1.number_input('Juros / multas / encargos (R$)',min_value=0.0,step=0.01,key=key+'_charges')
            gross=r['saldo']+dec(charges)
            a2.metric('Total com encargos','R$ '+money(gross))
            a1,a2=st.columns(2)
            discount=a1.number_input('Desconto (R$)',min_value=0.0,step=0.01,key=key+'_discount')
            total=gross-dec(discount)
            a2.metric('Total a receber','R$ '+money(total))
            if st.button('Preencher valor integral',key=key+'_fill'):
                st.session_state[key+'_amount']=float(max(Decimal(0),total))
            amount=st.number_input('Valor recebido (R$)',min_value=0.0,step=0.01,key=key+'_amount')
            st.metric('Saldo restante após a baixa','R$ '+money(max(Decimal(0),total-dec(amount))))
            memo=st.text_input('Observação / justificativa',key=key+'_memo')
            valid=total>=0 and dec(amount)<=total and dec(amount)+dec(discount)>0 and dt<=today_br() and (not (dec(charges) or dec(discount)) or bool(memo.strip()))
            if not valid: st.caption('CONFIRA O VALOR, A DATA E INFORME JUSTIFICATIVA PARA ENCARGOS OU DESCONTOS.')
            if st.button('Registrar baixa',key=key+'_save',disabled=not valid):
                a,b,d=map(dec,[amount,charges,discount]); saved=False
                with db() as conn:
                    conn.execute('SELECT id FROM installments WHERE id=%s FOR UPDATE',(r['id'],)); current=conn.execute(VIEW+' WHERE i.id=%s',(r['id'],)).fetchone()
                    if current is None or current['saldo']!=r['saldo'] or current['saldo']<=0 or a+d<=0 or a+d>current['saldo']+b or dt>today_br() or ((b or d) and not memo.strip()): st.error('SALDO ALTERADO OU DADOS INVÁLIDOS. ATUALIZE A CONSULTA.')
                    else:
                        conn.execute('INSERT INTO payments(installment,paid,amount,charges,discount,memo) VALUES (%s,%s,%s,%s,%s,%s)',(r['id'],dt,a,b,d,memo.upper())); saved=True
                if saved:
                    st.session_state['payment_saved']=True
                    st.session_state['pay_revision']=st.session_state.get('pay_revision',0)+1
                    st.rerun()
    payments=query("SELECT pay.*,i.loan, EXISTS(SELECT 1 FROM renegotiations rr WHERE rr.source_loan=i.loan AND rr.state='ATIVADA') AS locked_by_agreement FROM payments pay JOIN installments i ON i.id=pay.installment JOIN loans l ON l.id=i.loan JOIN people p ON p.id=l.client WHERE l.client=%s ORDER BY pay.id DESC",(debtor['id'],)); st.subheader('Histórico'); st.dataframe(upper_frame(pd.DataFrame([{'PAGAMENTO':x['id'],'DATA':x['paid'],'VALOR':x['amount'],'ENCARGOS':x['charges'],'DESCONTO':x['discount'],'OBSERVAÇÃO':x['memo'],'ESTORNADO':'SIM' if x['reversed'] else 'NÃO'} for x in payments])),hide_index=True)
    active=[x for x in payments if not x['reversed'] and not x.get('locked_by_agreement')]
    if any(x.get('locked_by_agreement') for x in payments): st.caption('PAGAMENTOS DE CONTRATOS JÁ RENEGOCIADOS PERMANECEM NO HISTÓRICO E ESTÃO BLOQUEADOS PARA ESTORNO.')
    if active:
        x=st.selectbox('Pagamento para estornar',active,format_func=lambda x:f"#{x['id']} - R$ {money(x['amount'])}")
        if st.checkbox('Confirmo o estorno') and st.button('Estornar'):
                try: query('UPDATE payments SET reversed=true WHERE id=%s',(x['id'],))
                except psycopg.Error: st.error('ESTORNO NÃO CONFIRMADO. CONSULTE A RENEGOCIAÇÃO E ATUALIZE OS DADOS.')
                else: st.rerun()

elif page=='Controle de caixa':
    st.title('Controle de caixa')
    st.caption('ENTRADAS EFETIVAMENTE RECEBIDAS, PELA DATA DO PAGAMENTO. ESTORNOS NÃO COMPÕEM O TOTAL. NÃO REPRESENTA SALDO BANCÁRIO OU LUCRO.')
    a,b=st.columns(2)
    start=a.date_input('Data inicial',value=today_br().replace(day=1),format='DD/MM/YYYY',key='cash_start')
    end=b.date_input('Data final',value=today_br(),format='DD/MM/YYYY',key='cash_end')
    if start>end: st.error('PERÍODO INVÁLIDO.'); st.stop()
    cash=query("""SELECT pay.id,pay.paid,pay.amount,pay.charges,pay.discount,pay.memo,pay.reversed,i.loan,i.number,p.name AS cliente FROM payments pay JOIN installments i ON i.id=pay.installment JOIN loans l ON l.id=i.loan JOIN people p ON p.id=l.client WHERE pay.paid BETWEEN %s AND %s ORDER BY pay.paid DESC,pay.id DESC""",(start,end))
    active=[x for x in cash if not x['reversed']]
    a,b,c=st.columns(3)
    a.metric('Total recebido','R$ '+money(sum(x['amount'] for x in active)))
    b.metric('Recebimentos',sum(x['amount']>0 for x in active))
    c.metric('Valores estornados','R$ '+money(sum(x['amount'] for x in cash if x['reversed'])))
    show=st.checkbox('Exibir também pagamentos estornados')
    display=cash if show else active
    if display:
        df=upper_frame(pd.DataFrame([{'DATA':x['paid'].strftime('%d/%m/%Y'),'CONTRATO':x['loan'],'PARCELA':x['number'],'CLIENTE':x['cliente'],'RECEBIDO (R$)':float(x['amount']),'ENCARGOS LANÇADOS (R$)':float(x['charges']),'DESCONTO (R$)':float(x['discount']),'SITUAÇÃO':'ESTORNADO' if x['reversed'] else 'ATIVO','OBSERVAÇÃO':x['memo']} for x in display]))
        st.dataframe(df,hide_index=True,column_config={col:st.column_config.NumberColumn(format='R$ %.2f') for col in df.columns if col.endswith('(R$)')})
        st.download_button('Exportar caixa em Excel',excel(df),'controle_caixa.xlsx')
    else: st.info('NENHUM RECEBIMENTO NO PERÍODO.')
    st.caption('CONTRATOS EXCLUÍDOS DEFINITIVAMENTE TAMBÉM DEIXAM DE APARECER NO CAIXA. ENCARGOS LANÇADOS NÃO SÃO NECESSARIAMENTE RECEBIDOS INTEGRALMENTE.')

else:
    st.title('Relatórios gerenciais')
    report=st.radio('Tipo de relatório',['Clientes inadimplentes','Contratos','Lucro','Parcelas','Pagamentos'],horizontal=True)
    loans=query("SELECT l.*,p.name AS cliente,p.tax AS cpf,p.phone AS telefone, "+AGREEMENT_FIELDS+" FROM loans l JOIN people p ON p.id=l.client "+AGREEMENT_JOINS+" ORDER BY l.issued DESC")
    if report not in ('Lucro','Clientes inadimplentes'):
        a,b=st.columns(2)
        cpf=a.text_input('CPF/CNPJ DO DEVEDOR',key='rel_devedor_cpf').strip()
        nome=b.text_input('NOME DO DEVEDOR',key='rel_devedor_nome').strip().casefold()
        if report=='Parcelas':
            situacao_parcelas=st.radio('SITUAÇÃO DAS PARCELAS',['Todas','Vencidas','A vencer','Pagas','Renegociadas'],horizontal=True,key='rel_parcelas_situacao')
            inicio_col,fim_col=st.columns(2)
            inicio_parcelas=inicio_col.date_input('DATA INICIAL DE VENCIMENTO',value=None,format='DD/MM/YYYY',key='rel_parcelas_inicio')
            fim_parcelas=fim_col.date_input('DATA FINAL DE VENCIMENTO',value=None,format='DD/MM/YYYY',key='rel_parcelas_fim')
            st.caption('DATAS OPCIONAIS. DEIXE EM BRANCO PARA CONSULTAR TODOS OS VENCIMENTOS.')
            st.button('LISTAR TODAS AS PARCELAS',key='rel_parcelas_todas',on_click=listar_todas_parcelas,
                      help='Limpa CPF e nome e lista parcelas de todos os clientes, respeitando a situação e o período selecionados.')
            if inicio_parcelas is not None and fim_parcelas is not None and inicio_parcelas > fim_parcelas:
                st.error('A DATA INICIAL NÃO PODE SER POSTERIOR À DATA FINAL.')
                st.stop()
        digits=''.join(ch for ch in cpf if ch.isdigit())
        if cpf and not digits:
            st.warning('INFORME UM CPF/CNPJ VÁLIDO.'); st.stop()
        loans=[x for x in loans if (not cpf or digits in ''.join(ch for ch in (x['cpf'] or '') if ch.isdigit())) and (not nome or nome in x['cliente'].casefold())]
    ids={x['id'] for x in loans}; data=[x for x in rows() if x['loan'] in ids]; out=[]
    by_id={x['id']:x for x in loans}
    if report=='Clientes inadimplentes':
        a,b=st.columns(2)
        start=a.date_input('DATA INICIAL DE VENCIMENTO',value=min((x['due'] for x in data if x['due']<today_br()),default=today_br()),format='DD/MM/YYYY')
        end=b.date_input('DATA FINAL DE VENCIMENTO',value=today_br(),format='DD/MM/YYYY')
        if start>end: st.error('PERÍODO INVÁLIDO.'); st.stop()
        grouped={}
        for l in loans:
            late=[x for x in data if x['loan']==l['id'] and start<=x['due']<=end and x['due']<today_br() and x['saldo']>0]
            if not late: continue
            r=grouped.setdefault(l['client'],{'Cliente':l['cliente'],'CPF/CNPJ':l['cpf'],'Telefone':l['telefone'],'Parcelas vencidas':0,'Saldo vencido (R$)':Decimal(0),'Dias em atraso':0})
            r['Parcelas vencidas']+=len(late); r['Saldo vencido (R$)']+=sum(x['saldo'] for x in late); r['Dias em atraso']=max(r['Dias em atraso'],max((today_br()-x['due']).days for x in late))
        out=list(grouped.values()); st.metric('Clientes inadimplentes',len(out)); st.metric('Total vencido','R$ '+money(sum(x['Saldo vencido (R$)'] for x in out)))
    elif report in ['Contratos','Lucro']:
        a,b=st.columns(2); start=a.date_input('Data inicial (emissão do contrato)',value=min((x['issued'] for x in loans),default=today_br()),format='DD/MM/YYYY'); end=b.date_input('Data final (emissão do contrato)',value=today_br(),format='DD/MM/YYYY')
        if start>end: st.error('Período inválido.'); st.stop()
        for l in loans:
            if not start<=l['issued']<=end: continue
            if report=='Lucro' and l.get('agreement_state') not in (None,'ATIVADA'): continue
            items=[x for x in data if x['loan']==l['id']]; received=sum(x['pago'] for x in items); interest=sum(x['interest'] for x in items); charges=sum(x['encargos'] for x in items); discount=sum(x['desconto'] for x in items)
            r={'Contrato':l['id'],'Cliente':l['cliente'],'CPF/CNPJ':l['cpf'],'Emissão':l['issued'].strftime('%d/%m/%Y'),'Capital (R$)':l['principal'],'Recebido (R$)':received,'Saldo (R$)':sum(x['saldo'] for x in items)}
            if report=='Lucro':
                negotiated_discount=max(Decimal(0),l['original_balance']-l['agreed_total']) if l.get('agreement_state')=='ATIVADA' else Decimal(0)
                disbursed=Decimal(0) if l.get('agreement_state')=='ATIVADA' else l['principal']
                r['Capital (R$)']=disbursed
                r.update({'Juros previstos (R$)':interest,'Encargos (R$)':charges,'Descontos (R$)':discount+negotiated_discount,'Resultado bruto projetado (R$)':interest+charges-discount-negotiated_discount,'Caixa menos capital (R$)':received-disbursed})
            else:
                situation=RENEG_LABELS[l['agreement_state']] if l.get('agreement_state') and l['agreement_state']!='ATIVADA' else 'Renegociado' if l.get('replacement_id') else 'Quitado' if items and all(x['saldo']<=0 for x in items) else 'Vencido' if any(x['saldo']>0 and x['due']<today_br() for x in items) else 'Em aberto'
                r.update({'Parcelas':len(items),'Situação':situation,'Contrato original':l.get('source_loan') or '', 'Novo acordo':l.get('replacement_id') or ''})
            out.append(r)
        if report=='Lucro':
            st.caption('RENEGOCIAÇÕES NÃO REPRESENTAM NOVA LIBERAÇÃO DE CAPITAL; DESCONTOS NEGOCIADOS REDUZEM O RESULTADO PROJETADO. PERÍODO PELA DATA DE EMISSÃO DO CONTRATO. VALORES RECEBIDOS E ENCARGOS SÃO ACUMULADOS ATÉ A CONSULTA, NÃO APENAS NO PERÍODO. RESULTADO BRUTO PROJETADO NÃO É LUCRO LÍQUIDO.')
            grouped={}
            for r in out:
                g=grouped.setdefault(r['Emissão'],{'Emissão':r['Emissão'],'Contratos':0})
                g['Contratos']+=1
                for k,v in r.items():
                    if k.endswith('(R$)'): g[k]=g.get(k,0)+v
            out=list(grouped.values())
            a,b=st.columns(2); a.metric('Resultado bruto projetado','R$ '+money(sum(x['Resultado bruto projetado (R$)'] for x in out))); b.metric('Caixa menos capital','R$ '+money(sum(x['Caixa menos capital (R$)'] for x in out)))
        else: st.metric('Contratos',len(out))
    elif report=='Parcelas':
        hoje=today_br()
        selecionadas=filtrar_parcelas_relatorio(data,situacao_parcelas,hoje,inicio_parcelas,fim_parcelas)
        selecionadas.sort(key=lambda x:(x['due'],x['loan'],x['number']))
        a,b=st.columns(2)
        a.metric('Quantidade de parcelas',len(selecionadas))
        b.metric('Saldo em aberto das parcelas','R$ '+money(sum(x['saldo'] for x in selecionadas if x['saldo']>0)))
        out=[{'Contrato':x['loan'],'Cliente':x['cliente'],'CPF/CNPJ':by_id[x['loan']]['cpf'],'Parcela':x['number'],'Vencimento':x['due'].strftime('%d/%m/%Y'),'Saldo (R$)':x['saldo'],'Situação':status(x)} for x in selecionadas]
    else:
        out=[{'Contrato':x['loan'],'Cliente':by_id[x['loan']]['cliente'],'CPF/CNPJ':by_id[x['loan']]['cpf'],'Data':x['paid'].strftime('%d/%m/%Y'),'Valor (R$)':x['amount'],'Encargos (R$)':x['charges'],'Desconto (R$)':x['discount'],'Estornado':'Sim' if x['reversed'] else 'Não'} for x in query('SELECT p.*,i.loan FROM payments p JOIN installments i ON i.id=p.installment ORDER BY p.paid DESC') if x['loan'] in ids]
    if out:
        df=pd.DataFrame(out)
        for col in df.columns:
            if col.endswith('(R$)'): df[col]=df[col].astype(float)
        df=upper_frame(df)
        st.dataframe(df,hide_index=True,column_config={col:st.column_config.NumberColumn(format='R$ %.2f') for col in df.columns if col.endswith('(R$)')})
        report_filename=report.lower().replace(' ','_')
        pdf_filtros=[]
        pdf_resumo=[]
        pdf_observacao=None
        if report not in ('Lucro','Clientes inadimplentes'):
            pdf_filtros.extend([('CPF/CNPJ DO DEVEDOR',cpf or 'TODOS'),('NOME DO DEVEDOR',nome or 'TODOS')])
        if report=='Parcelas':
            pdf_filtros.extend([('SITUAÇÃO',situacao_parcelas),('VENCIMENTO INICIAL',inicio_parcelas or 'SEM LIMITE'),('VENCIMENTO FINAL',fim_parcelas or 'SEM LIMITE')])
            pdf_resumo.append(('SALDO EM ABERTO DAS PARCELAS','R$ '+money(sum(x['Saldo (R$)'] for x in out if x['Saldo (R$)']>0))))
        elif report=='Clientes inadimplentes':
            pdf_filtros.extend([('VENCIMENTO INICIAL',start),('VENCIMENTO FINAL',end)])
            pdf_resumo.append(('TOTAL VENCIDO','R$ '+money(sum(x['Saldo vencido (R$)'] for x in out))))
        elif report in ('Contratos','Lucro'):
            pdf_filtros.extend([('EMISSÃO INICIAL',start),('EMISSÃO FINAL',end)])
            if report=='Lucro':
                pdf_resumo.extend([('RESULTADO BRUTO PROJETADO','R$ '+money(sum(x['Resultado bruto projetado (R$)'] for x in out))),('CAIXA MENOS CAPITAL','R$ '+money(sum(x['Caixa menos capital (R$)'] for x in out)))])
                pdf_observacao='RENEGOCIAÇÕES NÃO REPRESENTAM NOVA LIBERAÇÃO DE CAPITAL; DESCONTOS NEGOCIADOS REDUZEM O RESULTADO PROJETADO. PERÍODO PELA DATA DE EMISSÃO DO CONTRATO. VALORES RECEBIDOS E ENCARGOS SÃO ACUMULADOS ATÉ A CONSULTA, NÃO APENAS NO PERÍODO. RESULTADO BRUTO PROJETADO NÃO É LUCRO LÍQUIDO.'
        excel_col,pdf_col=st.columns(2)
        excel_col.download_button('Exportar relatório em Excel',excel(df),report_filename+'.xlsx',mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        pdf_col.download_button('Gerar relatório em PDF',relatorio_gerencial_pdf(report,out,pdf_filtros,pdf_resumo,pdf_observacao),report_filename+'.pdf',mime='application/pdf',key='rel_export_pdf')
    else: st.info('Nenhum registro para os filtros selecionados.')
