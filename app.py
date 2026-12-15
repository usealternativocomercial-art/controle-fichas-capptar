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
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, KeepTogether
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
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

def attachment_inputs(key):
    docs=st.file_uploader('ANEXAR DOCUMENTOS',type=['pdf','png','jpg','jpeg'],accept_multiple_files=True,key=key+'_docs')
    photo=st.file_uploader('ANEXAR SELFIE',type=['png','jpg','jpeg'],key=key+'_photo')
    return [('DOCUMENTO',f) for f in docs]+[('SELFIE',f) for f in [photo] if f is not None]
def validate_files(files):
    from PIL import Image
    for category,f in files:
        raw=f.getvalue()
        if not raw or len(raw)>10*1024*1024: raise ValueError('ARQUIVO VAZIO OU SUPERIOR A 10 MB.')
        if f.type=='application/pdf' and category=='DOCUMENTO' and raw.startswith(b'%PDF-'): continue
        try:
            with Image.open(BytesIO(raw)) as im:
                if im.format not in ('JPEG','PNG'): raise ValueError()
                im.verify()
        except Exception: raise ValueError('IMAGEM INVÁLIDA.')
def save_files(conn,person,files):
    for category,f in files:
        conn.execute('INSERT INTO client_attachments(person,category,filename,mime,content) VALUES (%s,%s,%s,%s,%s)',(person,category,Path(f.name).name,f.type,f.getvalue()))
def upper_frame(df):
    return df.rename(columns=lambda x:str(x).upper()).map(lambda x:x.upper() if isinstance(x,str) else x.strftime('%d/%m/%Y') if isinstance(x,date) else x)
VIEW='''SELECT i.*, p.name AS cliente, c.name AS credor, COALESCE(s.paid,0) AS pago, COALESCE(s.charges,0) AS encargos, COALESCE(s.discount,0) AS desconto, i.capital+i.interest-COALESCE(s.paid,0)+COALESCE(s.charges,0)-COALESCE(s.discount,0) AS saldo FROM installments i JOIN loans l ON l.id=i.loan JOIN people p ON p.id=l.client JOIN people c ON c.id=l.creditor LEFT JOIN (SELECT installment,SUM(amount) paid,SUM(charges) charges,SUM(discount) discount FROM payments WHERE NOT reversed GROUP BY installment) s ON s.installment=i.id'''
def rows(): return query(VIEW+' ORDER BY i.due,i.id')
def status(r): return 'Pago' if r['saldo']==0 else 'Vencido' if r['due']<today_br() else 'Parcial' if r['pago'] else 'Em aberto'
def excel(data):
    b=BytesIO(); pd.DataFrame(data).map(lambda v: ('\''+v) if isinstance(v,str) and v.startswith(('=','+','-','@')) else v).to_excel(b,index=False); return b.getvalue()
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
def contract(l,p,c,items):
    total=sum(x['capital']+x['interest'] for x in items); vals=[x['capital']+x['interest'] for x in items]; d=l['issued']; months='janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro'.split()
    m={'[CODIGO 6 DIG ALEATORIO]':str(l['id']),'[NOME COMPLETO DO DEVEDOR]':p['name'],'[ENDEREÇO COMPLETO DO DEVEDOR]':p['address'],'[CPF DO DEVEDOR]':p['tax'],'[RG DO DEVEDOR]':p['rg'],'[VALOR TOTAL DA DIVIDA]':money(total),'[VALOR TOTAL DA DIVIDA POR EXTENSO]':ext(total),'[NUMERO DE PARCELAS CONFORME O CONTRATO CADASTRADO':str(len(items)),'[VALOR DA PARCELA, E COM VALOR POR EXTENSO]':money(vals[0])+' ('+ext(vals[0])+')' if len(set(vals))==1 else 'variável, conforme cronograma anexo','[DATA DE VENCIMENTO DAS PARCELAS ]':'conforme cronograma anexo','[DIA]':str(d.day),'[MÊS]':'de '+months[d.month-1]+' de','[ANO]':str(d.year),'ONTERA AGROPECUARIA HOLDING LTDA':c['name'],'pessoa jurídica de direito privado':c['qualification'],'AVENIDA PAULISTA, 726 - SALA 1202, BELA VISTA - SÃO PAULO/SP, CEP: 01.310-100':c['address'],'CNPJ/MF sob nº 52.404.676/0001-44':('CPF' if len(''.join(filter(str.isdigit,c['tax'])))==11 else 'CNPJ')+' sob nº '+c['tax']}
    m.pop('[VALOR DA PARCELA, E COM VALOR POR EXTENSO]')
    m.pop('[DATA DE VENCIMENTO DAS PARCELAS ]')
    m['no valor de R$ [VALOR DA PARCELA, E COM VALOR POR EXTENSO] vencendo em [DATA DE VENCIMENTO DAS PARCELAS ]']='com os seguintes valores e vencimentos: '+ '; '.join(f"{x['number']}ª parcela: R$ {money(v)} ({ext(v)}), vencimento em {x['due']:%d/%m/%Y}" for x,v in zip(items,vals))
    if l['notes']=='Única':
        m['Para cada parcela descrita na\u00a0Cláusula 3, o\u00a0DEVEDOR\u00a0apresenta uma nota promissória, que custodiadas pelo\u00a0CREDOR, serão resgatadas na data de vencimento de cada parcela correspondente.'] = f'O DEVEDOR apresenta uma única nota promissória no valor total de R$ {money(total)} ({ext(total)}), com vencimento em {min(x["due"] for x in items):%d/%m/%Y}. O cronograma de pagamento da Cláusula 3 permanece aplicável. Os pagamentos serão abatidos do saldo da mesma dívida, vedada a cobrança em duplicidade. A nota será devolvida após a quitação integral.'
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
    i=0
    while i<len(paragraphs):
        line=paragraphs[i]
        if line.startswith('____'):
            block=[Spacer(1,64),Table([['']],colWidths=[430],rowHeights=[1],hAlign='LEFT',style=TableStyle([('LINEBELOW',(0,0),(-1,-1),0.8,colors.black)]))]
            i+=1
            while i<len(paragraphs) and not paragraphs[i].startswith('____'):
                block.append(Paragraph(escape(paragraphs[i]),body)); i+=1
            story.append(KeepTogether(block))
        else:
            story.append(Paragraph(escape(line),title if 'INSTRUMENTO PARTICULAR' in line else body)); i+=1
    def footer(canvas,doc):
        canvas.setFont('Helvetica',9); canvas.drawCentredString(A4[0]/2,25,f'Página {doc.page}')
    SimpleDocTemplate(out,pagesize=A4,rightMargin=45,leftMargin=45,topMargin=45,bottomMargin=45).build(story,onFirstPage=footer,onLaterPages=footer)
    return out.getvalue()
def notes(l,p,c,items,unique):
    out=BytesIO(); story=[]; groups=[items] if unique else [[x] for x in items]
    body=ParagraphStyle('note',fontName='Helvetica',fontSize=11,leading=16,spaceAfter=9)
    heading=ParagraphStyle('heading',parent=body,fontName='Helvetica-Bold',fontSize=17,leading=22,alignment=1)
    def para(t): return Paragraph(escape(t),body)
    for j,g in enumerate(groups):
        if j: story.append(PageBreak())
        v=sum(x['capital']+x['interest'] for x in g); due=min(x['due'] for x in g)
        content=[Paragraph('NOTA PROMISSÓRIA',heading),Spacer(1,10),Table([[para(f'Nº {l["id"]}/{j+1:03d}'),para(f'Vencimento: {due:%d/%m/%Y}'),para(f'R$ {money(v)}')]],colWidths=[130,190,175],style=TableStyle([('GRID',(0,0),(-1,-1),0.7,colors.black),('VALIGN',(0,0),(-1,-1),'MIDDLE'),('TOPPADDING',(0,0),(-1,-1),8)])),Spacer(1,16),para(f'No dia {due:%d/%m/%Y}, pagarei por esta única via de NOTA PROMISSÓRIA a {c["name"]}, CPF/CNPJ {c["tax"]}, ou à sua ordem, a quantia de R$ {money(v)} ({ext(v)}), em moeda corrente nacional.'),para(f'Praça de pagamento: {c["city"]}'),para(f'Emitente: {p["name"]}'),para(f'CPF/CNPJ: {p["tax"]}'),para(f'Endereço: {p["address"]}'),para(f'Local e data de emissão: {p["city"]}, {l["issued"]:%d/%m/%Y}'),KeepTogether([Spacer(1,85),Table([['']],colWidths=[430],rowHeights=[1],hAlign='LEFT',style=TableStyle([('LINEBELOW',(0,0),(-1,-1),0.8,colors.black)])),para('Assinatura do emitente')])]
        story.extend(content)
    SimpleDocTemplate(out,pagesize=A4,leftMargin=50,rightMargin=50,topMargin=55,bottomMargin=45).build(story)
    return out.getvalue()
def autentique_request(payload, pdf=None):
    import requests, json
    headers={'Authorization':'Bearer '+str(config('AUTENTIQUE_API_TOKEN'))}
    url='https://api.autentique.com.br/v2/graphql'
    if pdf is None:
        r=requests.post(url,headers=headers,json=payload,timeout=30)
    else:
        r=requests.post(url,headers=headers,data={'operations':json.dumps(payload),'map':json.dumps({'file':['variables.file']})},files={'file':('contrato.pdf',pdf,'application/pdf')},timeout=60)
    r.raise_for_status(); result=r.json()
    if result.get('errors') or not result.get('data'): raise ValueError('API recusou a operação; confira o painel Autentique.')
    return result['data']

def combined_pdf(l,p,c,items):
    from pypdf import PdfWriter
    writer=PdfWriter()
    for content in (contract(l,p,c,items),notes(l,p,c,items,l['notes']=='Única')):
        writer.append(BytesIO(content))
    out=BytesIO(); writer.write(out); writer.close(); return out.getvalue()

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
    try: pdf=combined_pdf(l,p,c,items)
    except Exception: st.error('Não foi possível preparar o PDF combinado.'); return
    st.download_button('CONFERIR PDF COMBINADO',pdf,f'ontera_{lid}.pdf',mime='application/pdf',key=f'combined_{lid}')
    with st.form(f'sign_form_{lid}'):
        signers=[]; contacts=[]; valid=True
        for i,(role,person) in enumerate([('CLIENTE',p),('CREDOR / REPRESENTANTE',c),('TESTEMUNHA 1',{}),('TESTEMUNHA 2',{})]):
            st.markdown('**'+role+'**')
            name=st.text_input('NOME',value=person.get('name') or '',key=f'sn_{lid}_{i}').strip()
            channel=st.radio('ENVIO',['E-mail','WhatsApp','SMS','Link por e-mail'],horizontal=True,key=f'sc_{lid}_{i}')
            email=st.text_input('E-MAIL',value=person.get('email') or '',key=f'se_{lid}_{i}').strip()
            phone=st.text_input('TELEFONE COM DDD',value=person.get('phone') or '',key=f'sp_{lid}_{i}').strip()
            s={'action':'SIGN' if i<2 else 'SIGN_AS_A_WITNESS'}
            if channel in ('E-mail','Link por e-mail'):
                valid=valid and bool(re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',email)); s['email']=email; contacts.append(email.lower())
                if channel=='Link por e-mail': s.update(name=name,delivery_method='DELIVERY_METHOD_LINK')
            else:
                digits=re.sub(r'\D','',phone)
                if len(digits) in (10,11): digits='55'+digits
                valid=valid and len(digits) in (12,13) and digits.startswith('55'); s.update(phone='+'+digits,delivery_method='DELIVERY_METHOD_WHATSAPP' if channel=='WhatsApp' else 'DELIVERY_METHOD_SMS'); contacts.append(digits)
            valid=valid and bool(name); signers.append(s)
        confirmed=st.checkbox('CONFIRMO OS QUATRO DESTINATÁRIOS, O PDF E QUE NÃO EXISTE SOLICITAÇÃO OU TÍTULO DUPLICADO.')
        submit=st.form_submit_button('SOLICITAR ASSINATURA')
    if not submit: return
    if not confirmed or not valid or len(set(contacts))!=4:
        st.error('Confirme o envio e informe quatro contatos válidos e distintos.'); return
    with db() as conn:
        reserved=conn.execute("INSERT INTO signature_requests(loan,state) VALUES(%s,'ENVIANDO') ON CONFLICT DO NOTHING RETURNING loan",(lid,)).fetchone()
    if not reserved: st.warning('Solicitação já registrada.'); return
    mutation='mutation($document: DocumentInput!, $signers: [SignerInput!]!, $file: Upload!) { createDocument(document:$document, signers:$signers, file:$file) { id name signatures { public_id name email action { name } link { short_link } } } }'
    try:
        with st.spinner('ENVIANDO AO AUTENTIQUE...'):
            result=autentique_request({'query':mutation,'variables':{'document':{'name':f'ONTERA CONTRATO {lid}'},'signers':signers,'file':None}},pdf)['createDocument']
            if not result or not result.get('id'): raise ValueError('Sem protocolo')
            query("UPDATE signature_requests SET remote_id=%s,state='ENVIADO',details=%s WHERE loan=%s",(result['id'],Jsonb(result),lid))
    except Exception:
        query("UPDATE signature_requests SET state='CONFERIR NO AUTENTIQUE' WHERE loan=%s",(lid,))
        st.error('Envio não confirmado. Confira o painel Autentique antes de qualquer nova tentativa.'); return
    st.success('Solicitação registrada no Autentique.'); st.rerun()

def signatures_page():
    import json
    st.title('ASSINATURAS')
    entries=query('SELECT * FROM signature_requests ORDER BY created_at DESC')
    if not entries: st.info('Nenhuma solicitação registrada.'); return
    for entry in entries:
        lid=entry['loan']; remote=entry['remote_id']
        with st.expander(f"CONTRATO {lid} — {entry['state']}"):
            st.write('PROTOCOLO:',remote or 'NÃO CONFIRMADO')
            if not remote: st.warning('Confira o painel Autentique. Reenvio automático bloqueado.'); continue
            if st.button('ATUALIZAR SITUAÇÃO',key=f'refresh_sig_{lid}'):
                try:
                    from psycopg.types.json import Jsonb
                    q='query { document(id:'+json.dumps(remote)+') { id name files { signed } signatures { public_id name email action { name } link { short_link } signed { created_at } rejected { created_at } } } }'
                    result=autentique_request({'query':q})['document']; sig=result['signatures']
                    state='RECUSADO' if any(x.get('rejected') for x in sig) else 'ASSINADO' if len(sig)==4 and all(x.get('signed') for x in sig) else 'PENDENTE'
                    query('UPDATE signature_requests SET state=%s,details=%s WHERE loan=%s',(state,Jsonb(result),lid)); st.rerun()
                except Exception: st.error('Não foi possível consultar o Autentique.')
            details=entry['details'] or {}
            for s in details.get('signatures',[]):
                st.write(s.get('name') or s.get('email') or 'SIGNATÁRIO', '—', 'ASSINADO' if s.get('signed') else 'RECUSADO' if s.get('rejected') else 'PENDENTE / NÃO CONSULTADO')
                link=(s.get('link') or {}).get('short_link')
                if link: st.code(link,language=None)
            if entry['state']=='ASSINADO' and (details.get('files') or {}).get('signed'):
                st.link_button('ABRIR PDF ASSINADO',details['files']['signed'])
            st.link_button('PAINEL AUTENTIQUE','https://painel.autentique.com.br/')

def emit_documents(l):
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
st.sidebar.title('Sistema • V3.5 WEB')
st.sidebar.caption('GESTÃO DE EMPRÉSTIMOS')
pages=['Dashboard','Clientes','Credores','Empréstimos','Consultar contratos','Financeiro','Controle de caixa','Relatórios','Assinaturas']
icons=['▦','♙','◆','＋','⌕','＄','▣','▤','✎']
if 'nav_page' not in st.session_state: st.session_state.nav_page=pages[0]
for label,icon in zip(pages,icons):
    if st.sidebar.button(icon+'  '+label.upper(),key='nav_'+label,type='primary' if st.session_state.nav_page==label else 'secondary',use_container_width=True):
        st.session_state.nav_page=label; st.rerun()
page=st.session_state.nav_page
if st.sidebar.button('Sair'): st.session_state.clear(); st.rerun()
if page=='Dashboard':
    st.title('Dashboard financeiro'); data=rows(); cols=st.columns(4)
    for col,label,val in zip(cols,['Capital emprestado','Recebido','Saldo a receber','Vencido'],[sum(x['capital'] for x in data),sum(x['pago'] for x in data),sum(x['saldo'] for x in data),sum(x['saldo'] for x in data if x['due']<today_br())]): col.metric(label,'R$ '+money(val))
    st.metric('Juros contratuais projetados (brutos)','R$ '+money(sum(x['interest'] for x in data)))
    if data: st.dataframe(upper_frame(pd.DataFrame([dict(x,situacao=status(x)) for x in data])),hide_index=True)
elif page in ['Clientes','Credores']:
    kind='cliente' if page=='Clientes' else 'credor'; st.title(page)
    if st.session_state.pop('person_saved',False): st.success('Cadastro salvo com sucesso!')
    with st.form('person_'+kind+'_'+str(st.session_state.get('person_revision',0))):
        st.subheader('Novo cadastro')
        a,b=st.columns(2)
        name=a.text_input('Nome / razão social'); tax=b.text_input('CPF/CNPJ'); rg=a.text_input('RG'); city=b.text_input('Cidade / UF'); phone=a.text_input('Telefone'); email=b.text_input('E-mail'); address=st.text_area('Endereço completo'); qual=st.radio('Tipo de pessoa',['pessoa física','pessoa jurídica de direito privado'],horizontal=True,format_func=lambda x:'PESSOA FÍSICA' if x=='pessoa física' else 'PESSOA JURÍDICA')
        files=[]
        limit=income=workplace=guarantee=None
        if kind=='cliente':
            st.subheader('Informações financeiras')
            a,b=st.columns(2); limit=a.number_input('Limite (R$)',min_value=0.0,value=None,step=100.0); income=b.number_input('Renda mensal (R$)',min_value=0.0,value=None,step=100.0)
            workplace=st.text_input('Local de trabalho'); guarantee=st.text_area('Garantia')
            files=attachment_inputs('new_'+str(st.session_state.get('person_revision',0)))
        if st.form_submit_button('Cadastrar'):
            if not all([name.strip(),tax.strip(),address.strip(),city.strip()]): st.error('Preencha os campos essenciais.')
            else:
                try: validate_files(files)
                except ValueError as e: st.error(str(e)); st.stop()
                with db() as conn:
                    person_id=conn.execute('INSERT INTO people(kind,name,tax,rg,address,phone,email,city,qualification,credit_limit,income,workplace,guarantee) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id',(kind,name.upper(),tax,rg.upper(),address.upper(),phone,email,city.upper(),qual,limit,income,workplace.upper() if workplace else workplace,guarantee.upper() if guarantee else guarantee)).fetchone()['id']
                    if kind=='cliente':
                        conn.execute("UPDATE people SET client_code=nextval('client_code_seq') WHERE id=%s",(person_id,))
                    save_files(conn,person_id,files)
                st.session_state.person_revision=st.session_state.get('person_revision',0)+1; st.session_state.person_saved=True; st.rerun()
    st.subheader('Cadastros existentes')
    people=query('SELECT * FROM people WHERE kind=%s ORDER BY name',(kind,))
    for person in people:
        with st.expander(f"{person['client_code']} — {person['name']} — {person['tax']}" if kind=='cliente' else f"{person['name']} — {person['tax']}"):
            st.write('**Endereço:**',person['address']); st.write('**Cidade / UF:**',person['city']); st.write('**RG:**',person['rg']); st.write('**Telefone:**',person['phone'] or 'Não informado'); st.write('**E-mail:**',person['email'] or 'Não informado')
            if kind=='cliente':
                with st.form('credit_'+str(person['id'])):
                    a,b=st.columns(2); lim=a.number_input('Limite (R$)',min_value=0.0,value=float(person['credit_limit']) if person['credit_limit'] is not None else None); inc=b.number_input('Renda mensal (R$)',min_value=0.0,value=float(person['income']) if person['income'] is not None else None)
                    work=st.text_input('Local de trabalho',value=person['workplace'] or ''); guar=st.text_area('Garantia',value=person['guarantee'] or '')
                    if st.form_submit_button('Atualizar informações financeiras'):
                        query('UPDATE people SET credit_limit=%s,income=%s,workplace=%s,guarantee=%s WHERE id=%s',(lim,inc,work.upper(),guar.upper(),person['id'])); st.session_state.person_saved=True; st.rerun()
                st.markdown('**DOCUMENTOS E SELFIES**')
                for att in query('SELECT id,category,filename,mime FROM client_attachments WHERE person=%s ORDER BY id',(person['id'],)):
                    if st.checkbox(att['category']+' — '+att['filename'],key='att_'+str(att['id'])):
                        raw=query('SELECT content FROM client_attachments WHERE id=%s AND person=%s',(att['id'],person['id']))[0]['content']
                        if att['category']=='SELFIE': st.image(bytes(raw),width=220)
                        st.download_button('BAIXAR ARQUIVO',bytes(raw),att['filename'],mime=att['mime'],key='dlatt_'+str(att['id']))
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
elif page=='Empréstimos':
    st.title(page)
    term=st.text_input('CPF DO CLIENTE',placeholder='000.000.000-00',key='loan_cpf').strip()
    digits=''.join(filter(str.isdigit,term))
    if len(digits)!=11 or any(not (ch.isdigit() or ch in '.- ') for ch in term):
        st.info('INFORME O CPF COMPLETO DO CLIENTE.'); st.stop()
    clients=query("SELECT * FROM people WHERE kind='cliente' AND regexp_replace(tax, '[^0-9]', '', 'g')=%s",(digits,))
    if len(clients)!=1: st.warning('CLIENTE NÃO ENCONTRADO OU CPF DUPLICADO.'); st.stop()
    p=clients[0]; st.success('CLIENTE: '+p['name'].upper())
    creditors=query("SELECT * FROM people WHERE kind='credor'")
    if not creditors: st.warning('CADASTRE UM CREDOR PRIMEIRO.'); st.stop()
    c=st.selectbox('CREDOR',creditors,format_func=lambda x:x['name'].upper())
    principal=st.number_input('CAPITAL EMPRESTADO (R$)',min_value=0.01,value=1000.0,step=0.01,format='%.2f')
    financed=st.number_input('TOTAL FINANCIADO (R$)',min_value=0.01,value=1200.0,step=0.01,format='%.2f')
    n=st.number_input('QUANTIDADE DE PARCELAS',1,360,3)
    issued=st.date_input('EMISSÃO/LIBERAÇÃO',value=today_br(),format='DD/MM/YYYY')
    penalty=st.number_input('MULTA DE REFERÊNCIA (%)',min_value=0.0)
    mora=st.number_input('MORA MENSAL DE REFERÊNCIA (%)',min_value=0.0)
    mode='Única'
    st.caption('NOTA PROMISSÓRIA ÚNICA — TOTAL FINANCIADO, PRIMEIRO VENCIMENTO.')
    method='Manual'; freq='Personalizada'
    rate=dec((dec(financed)-dec(principal))*100/dec(principal))
    st.caption('JUROS TOTAIS SOBRE O CAPITAL: '+str(rate)+'%')
    st.subheader('PREENCHIMENTO MANUAL DAS PARCELAS')
    revision=st.session_state.get('plan_revision',0)
    rows=[]
    for i in range(1,n+1):
        cols=st.columns([1,3,3]); cols[0].write(f'PARCELA {i:02d}')
        d=cols[1].date_input('VENCIMENTO',value=None,format='DD/MM/YYYY',key=f'manual_due_{p["id"]}_{revision}_{i}')
        v=cols[2].number_input('VALOR (R$)',min_value=0.0,value=0.0,step=0.01,format='%.2f',key=f'manual_value_{p["id"]}_{revision}_{i}')
        rows.append((i,d,dec(v)))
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
    if plan_error and not (st.session_state.get('contract_saved') and total==0): st.error(plan_error)
    overdue=query("SELECT * FROM ("+VIEW+" WHERE regexp_replace(p.tax, '[^0-9]', '', 'g')=regexp_replace(%s, '[^0-9]', '', 'g')) AS debt WHERE due<%s AND saldo>0",(p['tax'],today_br()))
    if overdue: st.error('EMPRÉSTIMO BLOQUEADO: CLIENTE POSSUI DÉBITOS VENCIDOS. SALDO VENCIDO: R$ '+money(sum(x['saldo'] for x in overdue)))
    if st.button('Efetivar empréstimo',disabled=bool(overdue) or bool(plan_error)):
        if plan_error: st.error(plan_error)
        else:
            with db() as conn:
                conn.execute('SELECT id FROM people WHERE id=%s FOR UPDATE',(p['id'],))
                if conn.execute("SELECT 1 FROM ("+VIEW+" WHERE regexp_replace(p.tax, '[^0-9]', '', 'g')=regexp_replace(%s, '[^0-9]', '', 'g')) AS debt WHERE due<%s AND saldo>0 LIMIT 1",(p['tax'],today_br())).fetchone():
                    st.error('EMPRÉSTIMO BLOQUEADO: CLIENTE POSSUI DÉBITOS VENCIDOS.'); st.stop()
                code=secrets.randbelow(900000)+100000
                while conn.execute('SELECT id FROM loans WHERE id=%s',(code,)).fetchone(): code=secrets.randbelow(900000)+100000
                conn.execute('INSERT INTO loans VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',(code,p['id'],c['id'],dec(principal),rate,method,freq,issued,mode,penalty,mora))
                for i,d,a,b in plan: conn.execute('INSERT INTO installments(loan,number,due,capital,interest) VALUES (%s,%s,%s,%s,%s)',(code,i,d,a,b))
            st.session_state['contract_selected']=code
            st.session_state['contract_saved']=code
            st.session_state['plan_revision']=st.session_state.get('plan_revision',0)+1
            st.rerun()
    if st.session_state.get('contract_saved'):
        saved=st.session_state['contract_saved']
        st.success(f"Contrato {saved} criado com sucesso! Consulte também no menu Consultar contratos.")
        found=query('SELECT * FROM loans WHERE id=%s',(saved,))
        if found: emit_documents(found[0])
        else: st.session_state.pop('contract_saved',None)
elif page=='Consultar contratos':
    st.title('Consultar contratos')
    st.caption('Localize contratos cadastrados e consulte parcelas e documentos.')
    term=st.text_input('CPF do cliente',placeholder='000.000.000-00').strip()
    digits=''.join(filter(str.isdigit,term))
    if not term: st.info('Informe o CPF completo para consultar os contratos.'); st.stop()
    if len(digits)!=11 or any(not (ch.isdigit() or ch in '.- ') for ch in term): st.warning('Informe um CPF com 11 dígitos.'); st.stop()
    ls=query("SELECT l.*, p.name AS cliente,p.tax AS cpf,c.name AS credor FROM loans l JOIN people p ON p.id=l.client JOIN people c ON c.id=l.creditor WHERE regexp_replace(p.tax, '[^0-9]', '', 'g')=%s ORDER BY l.issued DESC,l.id DESC",(digits,))
    st.caption(f'{len(ls)} contrato(s) encontrado(s)')
    for l in ls:
        selected=l['id']
        with st.expander(f"Contrato {selected} — {l['cliente']} — {l['issued'].strftime('%d/%m/%Y')}",expanded=len(ls)==1):
            st.write('**Credor:**',l['credor'])
            data=query(VIEW+' WHERE i.loan=%s ORDER BY i.number',(selected,))
            cols=st.columns(3)
            for col,label,val in zip(cols,['Valor contratado','Recebido','Saldo a receber'],[sum(x['capital']+x['interest'] for x in data),sum(x['pago'] for x in data),sum(x['saldo'] for x in data)]): col.metric(label,'R$ '+money(val))
            st.dataframe(pd.DataFrame([{'Parcela':x['number'],'Vencimento':x['due'].strftime('%d/%m/%Y'),'Valor':'R$ '+money(x['capital']+x['interest']),'Saldo':'R$ '+money(x['saldo']),'Situação':status(x)} for x in data]),hide_index=True)
            emit_documents(l)
            st.warning('A EXCLUSÃO REMOVE DEFINITIVAMENTE O CONTRATO, PARCELAS, PAGAMENTOS E ESTORNOS. NÃO CANCELA DOCUMENTOS JÁ ASSINADOS.')
            if st.checkbox('CONFIRMO A EXCLUSÃO DEFINITIVA',key=f'confirm_loan_{selected}'):
                if st.button('EXCLUIR CONTRATO',key=f'delete_loan_{selected}',disabled=bool(query('SELECT loan FROM signature_requests WHERE loan=%s',(selected,)))):
                    with db() as conn:
                        conn.execute('SELECT id FROM loans WHERE id=%s FOR UPDATE',(selected,))
                        conn.execute('SELECT id FROM installments WHERE loan=%s ORDER BY id FOR UPDATE',(selected,))
                        conn.execute('DELETE FROM payments WHERE installment IN (SELECT id FROM installments WHERE loan=%s)',(selected,))
                        conn.execute('DELETE FROM installments WHERE loan=%s',(selected,))
                        conn.execute('DELETE FROM loans WHERE id=%s',(selected,))
                    if st.session_state.get('contract_saved')==selected: st.session_state.pop('contract_saved',None)
                    st.rerun()
    if not ls: st.info('Nenhum contrato encontrado para este CPF.')
elif page=='Assinaturas':
    signatures_page()
elif page=='Financeiro':
    st.title(page)
    term=st.text_input('CPF DO DEVEDOR',placeholder='000.000.000-00').strip()
    digits=''.join(filter(str.isdigit,term))
    if not term: st.info('INFORME O CPF DO DEVEDOR.'); st.stop()
    if len(digits)!=11 or any(not (ch.isdigit() or ch in '.- ') for ch in term): st.warning('INFORME UM CPF COM 11 DÍGITOS.'); st.stop()
    data=query(VIEW+" WHERE regexp_replace(p.tax, '[^0-9]', '', 'g')=%s ORDER BY i.due,i.id",(digits,))
    pending=[x for x in data if x['saldo']>0]
    st.metric('SALDO EM ABERTO','R$ '+money(sum(x['saldo'] for x in pending)))
    if pending: st.dataframe(pd.DataFrame([{'CONTRATO':x['loan'],'CLIENTE':x['cliente'].upper(),'PARCELA':x['number'],'VENCIMENTO':x['due'].strftime('%d/%m/%Y'),'SALDO':'R$ '+money(x['saldo']),'SITUAÇÃO':status(x).upper()} for x in pending]),hide_index=True)
    else: st.info('NENHUM DÉBITO EM ABERTO PARA ESTE CPF.')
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
    payments=query("SELECT pay.* FROM payments pay JOIN installments i ON i.id=pay.installment JOIN loans l ON l.id=i.loan JOIN people p ON p.id=l.client WHERE regexp_replace(p.tax, '[^0-9]', '', 'g')=%s ORDER BY pay.id DESC",(digits,)); st.subheader('Histórico'); st.dataframe(upper_frame(pd.DataFrame([{'PAGAMENTO':x['id'],'DATA':x['paid'],'VALOR':x['amount'],'ENCARGOS':x['charges'],'DESCONTO':x['discount'],'OBSERVAÇÃO':x['memo'],'ESTORNADO':'SIM' if x['reversed'] else 'NÃO'} for x in payments])),hide_index=True)
    active=[x for x in payments if not x['reversed']]
    if active:
        x=st.selectbox('Pagamento para estornar',active,format_func=lambda x:f"#{x['id']} - R$ {money(x['amount'])}")
        if st.checkbox('Confirmo o estorno') and st.button('Estornar'): query('UPDATE payments SET reversed=true WHERE id=%s',(x['id'],)); st.rerun()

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
    loans=query("SELECT l.*,p.name AS cliente,p.tax AS cpf,p.phone AS telefone FROM loans l JOIN people p ON p.id=l.client ORDER BY l.issued DESC")
    if report not in ('Lucro','Clientes inadimplentes'):
        a,b=st.columns(2)
        cpf=a.text_input('CPF/CNPJ DO DEVEDOR').strip()
        nome=b.text_input('NOME DO DEVEDOR').strip().casefold()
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
            items=[x for x in data if x['loan']==l['id']]; received=sum(x['pago'] for x in items); interest=sum(x['interest'] for x in items); charges=sum(x['encargos'] for x in items); discount=sum(x['desconto'] for x in items)
            r={'Contrato':l['id'],'Cliente':l['cliente'],'CPF/CNPJ':l['cpf'],'Emissão':l['issued'].strftime('%d/%m/%Y'),'Capital (R$)':l['principal'],'Recebido (R$)':received,'Saldo (R$)':sum(x['saldo'] for x in items)}
            if report=='Lucro': r.update({'Juros previstos (R$)':interest,'Encargos (R$)':charges,'Descontos (R$)':discount,'Resultado bruto projetado (R$)':interest+charges-discount,'Caixa menos capital (R$)':received-l['principal']})
            else: r.update({'Parcelas':len(items),'Situação':'Quitado' if items and all(x['saldo']<=0 for x in items) else 'Vencido' if any(x['saldo']>0 and x['due']<today_br() for x in items) else 'Em aberto'})
            out.append(r)
        if report=='Lucro':
            st.caption('PERÍODO PELA DATA DE EMISSÃO DO CONTRATO. VALORES RECEBIDOS E ENCARGOS SÃO ACUMULADOS ATÉ A CONSULTA, NÃO APENAS NO PERÍODO. RESULTADO BRUTO PROJETADO NÃO É LUCRO LÍQUIDO.')
            grouped={}
            for r in out:
                g=grouped.setdefault(r['Emissão'],{'Emissão':r['Emissão'],'Contratos':0})
                g['Contratos']+=1
                for k,v in r.items():
                    if k.endswith('(R$)'): g[k]=g.get(k,0)+v
            out=list(grouped.values())
            a,b=st.columns(2); a.metric('Resultado bruto projetado','R$ '+money(sum(x['Resultado bruto projetado (R$)'] for x in out))); b.metric('Caixa menos capital','R$ '+money(sum(x['Caixa menos capital (R$)'] for x in out)))
        else: st.metric('Contratos',len(out))
    elif report=='Parcelas': out=[{'Contrato':x['loan'],'Cliente':x['cliente'],'CPF/CNPJ':by_id[x['loan']]['cpf'],'Parcela':x['number'],'Vencimento':x['due'].strftime('%d/%m/%Y'),'Saldo (R$)':x['saldo'],'Situação':status(x)} for x in data]
    else:
        out=[{'Contrato':x['loan'],'Cliente':by_id[x['loan']]['cliente'],'CPF/CNPJ':by_id[x['loan']]['cpf'],'Data':x['paid'].strftime('%d/%m/%Y'),'Valor (R$)':x['amount'],'Encargos (R$)':x['charges'],'Desconto (R$)':x['discount'],'Estornado':'Sim' if x['reversed'] else 'Não'} for x in query('SELECT p.*,i.loan FROM payments p JOIN installments i ON i.id=p.installment ORDER BY p.paid DESC') if x['loan'] in ids]
    if out:
        df=pd.DataFrame(out)
        for col in df.columns:
            if col.endswith('(R$)'): df[col]=df[col].astype(float)
        df=upper_frame(df)
        st.dataframe(df,hide_index=True,column_config={col:st.column_config.NumberColumn(format='R$ %.2f') for col in df.columns if col.endswith('(R$)')})
        st.download_button('Exportar relatório em Excel',excel(df),report.lower().replace(' ','_')+'.xlsx')
    else: st.info('Nenhum registro para os filtros selecionados.')
