import streamlit as st
import psycopg
from psycopg.rows import dict_row
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from datetime import date
import pandas as pd
import re
import json
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

st.set_page_config(page_title='Capptar | Controle de Fichas V9.5', layout='wide')
ph=PasswordHasher()
STATUS=['Localizado','Não localizado','Aguardando mandado','Pedir mandado','Apreendido','Restituído','Removido']
FIELDS={'marca':'Marca','modelo':'Modelo','ano':'Ano','cor':'Cor','placa':'Placa','assessoria':'Assessoria','banco':'Banco','nome':'Nome','codigo_controle':'Código do controle'}
FIELDS.update({'radar_interno':'Radar interno','radar_externo':'Radar externo'})
FIELDS['observacoes']='Observações'
FIELDS['forma_captacao']='Forma de captação'
CAPTACAO=('ATIVA','RECEPTIVA')
RADARS=('radar_interno','radar_externo')
MONEY=['honorarios','estadias','remocao','extra','chaveiro','outros']
def consultar_falcon(placa):
    placa = re.sub(r'[ -]', '', placa.upper().strip())
    if not re.fullmatch(r'[A-Z]{3}[0-9][A-Z0-9][0-9]{2}', placa):
        raise ValueError('INFORME UMA PLACA VÁLIDA.')
    token = str(st.secrets.get('FALCON_API_TOKEN', '')).strip()
    if not token:
        raise ValueError('TOKEN FALCON NÃO CONFIGURADO.')
    req = Request(f'https://beta.falcon-server.com.br/data-hub/private/v1/vehicles/{placa}/search', headers={'Authorization': 'Bearer '+token, 'Accept': 'application/json', 'User-Agent': 'Capptar/1.0'})
    try:
        with urlopen(req, timeout=20) as response:
            data = json.load(response).get('data')
    except HTTPError as exc:
        messages = {400:'SOLICITAÇÃO RECUSADA.', 401:'AUTENTICAÇÃO RECUSADA.', 403:'ACESSO PROIBIDO.', 404:'PLACA OU SERVIÇO NÃO LOCALIZADO.', 429:'LIMITE DE CONSULTAS ATINGIDO.'}
        detail = ''
        try:
            raw = exc.read(16384).decode('utf-8', errors='replace')
            payload = json.loads(raw)
            if isinstance(payload, dict):
                parts = []
                for obj in (payload, payload.get('error'), payload.get('detail')):
                    if isinstance(obj, dict):
                        for key in ('code','message','error','detail','reason','error_description'):
                            val = obj.get(key)
                            if isinstance(val, str) and val not in parts:
                                parts.append(val)
                detail = ' | '.join(parts)
            if not detail and isinstance(payload, str):
                detail = payload
        except (ValueError, OSError, AttributeError):
            pass
        detail = detail.replace(token, '[OCULTO]').replace(placa, '[PLACA]')
        detail = re.sub(r'(?i)fdx_[A-Za-z0-9_-]+|Bearer\s+[^\s,;]+', '[OCULTO]', detail)
        detail = re.sub(r'https?://[^\s]+', '[URL OCULTA]', detail)
        detail = re.sub(r'[\x00-\x1f\x7f]', ' ', detail)[:400]
        # Never show raw response bodies, headers or credentials.
        msg = f'FALCON HTTP {exc.code}: {messages.get(exc.code, "SERVIÇO INDISPONÍVEL.")}'
        if detail:
            msg += ' MOTIVO INFORMADO: ' + detail
        else:
            msg += ' A API NÃO FORNECEU MOTIVO JSON LEGÍVEL.'
        raise ValueError(msg) from None
    except (URLError, TimeoutError, OSError):
        raise ValueError('FALCON: FALHA DE CONEXÃO OU TEMPO LIMITE. PREENCHA MANUALMENTE.') from None
    except (ValueError, AttributeError):
        raise ValueError('FALCON: RESPOSTA EM FORMATO INESPERADO. PREENCHA MANUALMENTE.') from None
    if not isinstance(data, dict):
        raise ValueError('NENHUM DADO VEICULAR RETORNADO.')
    def clean(k):
        v=data.get(k)
        return str(v).strip().upper() if isinstance(v,(str,int)) else ''
    if clean('placa') and re.sub(r'[ -]', '', clean('placa')) != placa:
        raise ValueError('A API RETORNOU UMA PLACA DIFERENTE.')
    ano, modelo_ano = clean('ano'), clean('ano_modelo')
    result={'marca':clean('marca'),'modelo':clean('modelo'),'cor':clean('cor'),'ano':f'{ano}/{modelo_ano}' if ano and modelo_ano else ano or modelo_ano}
    if not any(result.values()):
        raise ValueError('NENHUM DADO BÁSICO RETORNADO.')
    return result

def conn():
    return psycopg.connect(st.secrets['DATABASE_URL'], sslmode='require', row_factory=dict_row, connect_timeout=10)
def query(sql,args=()):
    with conn() as c:
        return c.execute(sql,args).fetchall()
def audit(c,uid,action,fid=None):
    c.execute('INSERT INTO capptar.historico(usuario_id,acao,ficha_id) VALUES (%s,%s,%s)',(uid,action,fid))
def verify(h,p):
    try: return ph.verify(h,p)
    except (VerificationError,ValueError): return False

def upper_frame(rows):
    df=pd.DataFrame(rows)
    for k in df.columns:
        df[k]=df[k].map(lambda v:v.upper() if isinstance(v,str) else v)
    df.columns=[str(k).upper() for k in df.columns]
    return df

def admin_lock(c,u):
    if not c.execute("SELECT id FROM capptar.usuarios WHERE id=%s AND ativo AND perfil='Administrador' FOR SHARE",(u['id'],)).fetchone():
        raise PermissionError('ADMIN')

def brl(v):
    return 'R$ '+f'{v:,.2f}'.replace(',','X').replace('.',',').replace('X','.')

def export8(rows,name):
    df=upper_frame(rows)
    st.dataframe(df,hide_index=True)
    for k in df.columns:
        df[k]=df[k].map(lambda v:"'"+v if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')) else v)
    st.download_button('EXPORTAR CSV',df.to_csv(index=False,sep=';').encode('utf-8-sig'),name,key=name)

def prestadores(u):
    st.subheader('PRESTADORES DE SERVIÇOS')
    rows=query('SELECT * FROM capptar.prestadores ORDER BY nome,id')
    export8(rows,'prestadores.csv')
    opts={r['id']:r for r in rows}
    pid=st.selectbox('PRESTADOR',[None]+list(opts),format_func=lambda x: 'NOVO PRESTADOR' if x is None else f"{opts[x]['nome']} (ID {x})")
    old=opts.get(pid,{})
    fields={'nome':'NOME / RAZÃO SOCIAL','documento':'CPF / CNPJ','telefone':'TELEFONE','email':'E-MAIL','cidade':'CIDADE','uf':'UF','servicos':'TIPOS DE SERVIÇO','pix':'CHAVE PIX','dados_bancarios':'DADOS BANCÁRIOS','observacoes':'OBSERVAÇÕES'}
    with st.form(f'prestador_{pid}'):
        vals={k:st.text_input(label,value=old.get(k) or '') for k,label in fields.items()}
        active=st.checkbox('ATIVO',old.get('ativo',True))
        if st.form_submit_button('SALVAR PRESTADOR'):
            if not vals['nome'].strip(): st.error('INFORME O NOME.'); return
            vals={k:v.strip() if k in ('email','pix','dados_bancarios') else v.strip().upper() for k,v in vals.items()}
            with conn() as c:
                admin_lock(c,u)
                if pid is None:
                    c.execute('INSERT INTO capptar.prestadores ('+','.join(fields)+',ativo) VALUES ('+','.join(['%s']*(len(fields)+1))+')',(*vals.values(),active))
                else:
                    c.execute('UPDATE capptar.prestadores SET '+','.join(k+'=%s' for k in fields)+',ativo=%s WHERE id=%s',(*vals.values(),active,pid))
                audit(c,u['id'],'CADASTRO / EDIÇÃO DE PRESTADOR')
            st.session_state.fin_msg='PRESTADOR SALVO COM SUCESSO.'; st.rerun()

def financeiro(u):
    from decimal import Decimal
    st.subheader('FINANCEIRO')
    labels=dict(zip(MONEY,['HONORÁRIOS','ESTADIAS','REMOÇÃO','EXTRA','CHAVEIRO','OUTROS']))
    rows=query('''SELECT t.*,f.placa,f.assessoria,f.banco,f.codigo_controle,a.data_apreensao,p.nome AS prestador,coalesce(b.baixado,0) AS baixado FROM capptar.financeiro_titulos t JOIN capptar.fichas f ON f.id=t.ficha_id JOIN capptar.apreensoes a ON a.ficha_id=f.id LEFT JOIN capptar.prestadores p ON p.id=t.prestador_id LEFT JOIN (SELECT titulo_id,sum(valor) AS baixado FROM capptar.financeiro_baixas WHERE NOT estornado GROUP BY titulo_id) b ON b.titulo_id=t.id ORDER BY t.id''')
    for r in rows:
        r['saldo']=r['valor']-r['baixado']
        r['situacao']='QUITADO' if not r['saldo'] else 'VENCIDO' if r['vencimento'] and r['vencimento']<date.today() else 'PARCIAL' if r['baixado'] else 'PENDENTE'
    tab,manage,cash=st.tabs(['PAINEL E RELATÓRIOS','LANÇAMENTOS E BAIXAS','FLUXO DE CAIXA'])
    with tab:
        filtered=rows[:]
        for k in ('placa','assessoria','banco','prestador','situacao','codigo_controle'):
            sel=st.selectbox(k.upper(),['TODOS']+sorted({str(r[k]) for r in filtered if r[k]}),key='fin_filter_'+k)
            if sel!='TODOS': filtered=[r for r in filtered if str(r[k])==sel]
        if st.checkbox('FILTRAR DATA DE APREENSÃO'):
            a=st.date_input('DE',date.today().replace(day=1),format='DD/MM/YYYY',key='fin_start'); b=st.date_input('ATÉ',date.today(),format='DD/MM/YYYY',key='fin_end'); filtered=[r for r in filtered if a<=r['data_apreensao']<=b]
        rec=sum(r['valor'] for r in filtered if r['natureza']=='RECEBER'); cost=sum(r['valor'] for r in filtered if r['natureza']=='PAGAR'); got=sum(r['baixado'] for r in filtered if r['natureza']=='RECEBER'); paid=sum(r['baixado'] for r in filtered if r['natureza']=='PAGAR')
        for i,(label,v) in enumerate([('RECEITA PREVISTA',rec),('CUSTO PREVISTO',cost),('RECEBIDO',got),('PAGO',paid),('A RECEBER',rec-got),('A PAGAR',cost-paid),('LUCRO PREVISTO',rec-cost),('RESULTADO DE CAIXA',got-paid)]):
            if i%4==0: cols=st.columns(4)
            cols[i%4].metric(label,brl(v))
        st.caption('RESULTADO DIRETO DOS SERVIÇOS LANÇADOS, SEM IMPOSTOS OU DESPESAS GERAIS NÃO CADASTRADAS.')
        export8(filtered,'financeiro.csv')
    with manage:
        fichas={r['ficha_id']:r['placa'] for r in rows}
        if not fichas: st.info('NENHUMA APREENSÃO REGISTRADA.'); return
        fid=st.selectbox('PLACA',list(fichas),format_func=lambda x:fichas[x],key='fin_ficha')
        providers={r['id']:r['nome'] for r in query('SELECT id,nome FROM capptar.prestadores WHERE ativo ORDER BY nome')}
        with st.expander('NOVO CUSTO / CONTA A PAGAR'):
            if not providers: st.info('CADASTRE UM PRESTADOR ATIVO PRIMEIRO.')
            else:
                with st.form(f'cost_{fid}',clear_on_submit=True):
                    service=st.selectbox('SERVIÇO',MONEY,format_func=labels.get); provider=st.selectbox('PRESTADOR',list(providers),format_func=providers.get); amount=st.number_input('VALOR CONTRATADO',min_value=0.0,step=0.01); due=st.date_input('VENCIMENTO',date.today(),format='DD/MM/YYYY')
                    if st.form_submit_button('LANÇAR CUSTO'):
                        if amount<=0: st.error('INFORME UM VALOR POSITIVO.'); return
                        with conn() as c:
                            admin_lock(c,u)
                            c.execute('SELECT id FROM capptar.fichas WHERE id=%s FOR UPDATE',(fid,))
                            if not c.execute('SELECT id FROM capptar.apreensoes WHERE ficha_id=%s',(fid,)).fetchone(): raise ValueError('FICHA SEM APREENSAO')
                            c.execute("INSERT INTO capptar.financeiro_titulos(ficha_id,servico,natureza,prestador_id,valor,vencimento) VALUES (%s,%s,'PAGAR',%s,%s,%s)",(fid,service,provider,Decimal(str(amount)),due)); audit(c,u['id'],'NOVO CUSTO FINANCEIRO',fid)
                        st.session_state.fin_msg='CUSTO LANÇADO.'; st.rerun()
        titles={r['id']:r for r in rows if r['ficha_id']==fid}
        st.dataframe(upper_frame(list(titles.values())),hide_index=True)
        tid=st.selectbox('CONTA / SERVIÇO',list(titles),format_func=lambda x:f"{titles[x]['natureza']} | {labels[titles[x]['servico']]} | {titles[x]['prestador'] or ''} | ID {x}")
        t=titles[tid]; st.metric('SALDO DA CONTA',brl(t['saldo']))
        with st.form(f'edit_title_{tid}'):
            due=st.date_input('VENCIMENTO',t['vencimento'],format='DD/MM/YYYY'); value=st.number_input('VALOR PREVISTO',min_value=0.0,value=float(t['valor']),step=0.01,disabled=t['natureza']=='RECEBER')
            if st.form_submit_button('ATUALIZAR CONTA'):
                with conn() as c:
                    admin_lock(c,u)
                    c.execute('SELECT id FROM capptar.fichas WHERE id=%s FOR UPDATE',(fid,))
                    if t['natureza']=='PAGAR': c.execute('UPDATE capptar.financeiro_titulos SET valor=%s,vencimento=%s WHERE id=%s',(Decimal(str(value)),due,tid))
                    else: c.execute('UPDATE capptar.financeiro_titulos SET vencimento=%s WHERE id=%s',(due,tid))
                    audit(c,u['id'],'EDIÇÃO DE CONTA FINANCEIRA',fid)
                st.rerun()
        with st.form(f'baixa_{tid}',clear_on_submit=True):
            amount=st.number_input('VALOR DA BAIXA',min_value=0.0,step=0.01); day=st.date_input('DATA DA BAIXA',date.today(),max_value=date.today(),format='DD/MM/YYYY'); method=st.selectbox('FORMA',['PIX','TRANSFERÊNCIA','BOLETO','DINHEIRO','OUTROS']); note=st.text_input('OBSERVAÇÃO')
            if st.form_submit_button('DAR BAIXA'):
                v=Decimal(str(amount)).quantize(Decimal('0.01'))
                with conn() as c:
                    admin_lock(c,u)
                    c.execute('SELECT id FROM capptar.fichas WHERE id=%s FOR UPDATE',(fid,))
                    locked=c.execute('SELECT valor FROM capptar.financeiro_titulos WHERE id=%s FOR UPDATE',(tid,)).fetchone()
                    used=c.execute('SELECT coalesce(sum(valor),0) AS total FROM capptar.financeiro_baixas WHERE titulo_id=%s AND NOT estornado',(tid,)).fetchone()['total']
                    if not locked or v<=0 or v>locked['valor']-used: st.error('VALOR INVÁLIDO OU SUPERIOR AO SALDO.'); return
                    c.execute('INSERT INTO capptar.financeiro_baixas(titulo_id,valor,data_baixa,forma,observacao,usuario_id) VALUES (%s,%s,%s,%s,%s,%s)',(tid,v,day,method,note.strip().upper(),u['id'])); audit(c,u['id'],f'BAIXA FINANCEIRA CONTA {tid}',fid)
                st.session_state.fin_msg='BAIXA REGISTRADA.'; st.rerun()
        movements=query('SELECT * FROM capptar.financeiro_baixas WHERE titulo_id=%s ORDER BY id DESC',(tid,)); st.dataframe(upper_frame(movements),hide_index=True)
        valid={r['id']:r for r in movements if not r['estornado']}
        if valid:
            bid=st.selectbox('BAIXA PARA ESTORNAR',list(valid),format_func=lambda x:f"ID {x} | {brl(valid[x]['valor'])}")
            if st.checkbox('CONFIRMO O ESTORNO') and st.button('ESTORNAR BAIXA'):
                with conn() as c:
                    admin_lock(c,u); c.execute('SELECT id FROM capptar.fichas WHERE id=%s FOR UPDATE',(fid,)); c.execute('SELECT id FROM capptar.financeiro_titulos WHERE id=%s FOR UPDATE',(tid,))
                    if c.execute('UPDATE capptar.financeiro_baixas SET estornado=true,estornado_em=now(),estornado_por=%s WHERE id=%s AND titulo_id=%s AND NOT estornado',(u['id'],bid,tid)).rowcount: audit(c,u['id'],f'ESTORNO BAIXA {bid}',fid)
                st.rerun()
    with cash:
        a=st.date_input('INÍCIO',date.today().replace(day=1),format='DD/MM/YYYY'); b=st.date_input('FIM',date.today(),format='DD/MM/YYYY')
        mov=query('''SELECT b.id,b.data_baixa,b.valor,b.forma,b.estornado,t.natureza,t.servico,f.placa,p.nome AS prestador FROM capptar.financeiro_baixas b JOIN capptar.financeiro_titulos t ON t.id=b.titulo_id JOIN capptar.fichas f ON f.id=t.ficha_id LEFT JOIN capptar.prestadores p ON p.id=t.prestador_id WHERE b.data_baixa BETWEEN %s AND %s ORDER BY b.data_baixa,b.id''',(a,b))
        st.metric('RESULTADO DE CAIXA NO PERÍODO',brl(sum(r['valor']*(1 if r['natureza']=='RECEBER' else -1) for r in mov if not r['estornado'])))
        export8(mov,'fluxo_caixa.csv')

def main():
    st.markdown("""<style>[data-testid=stTextInput] input:not([type=password]) {text-transform:uppercase;} [data-testid=stSidebar] button {justify-content:flex-start; border-radius:8px; min-height:44px;} [data-testid=stSidebar] button[kind=primary] {background:#176b32;color:white;border-color:#176b32;} </style>""",unsafe_allow_html=True)
    if st.session_state.pop('reset_ficha',False):
        st.session_state['ficha_generation']=st.session_state.get('ficha_generation',0)+1
        for k in ('ficha_select','ficha_search','ficha_filter','ficha_last_search'):
            st.session_state.pop(k,None)
    if st.session_state.pop('deleted_ficha',False): st.success('FICHA EXCLUÍDA COM SUCESSO.')
    if st.session_state.pop('saved_ficha',False): st.success('REGISTRO SALVO COM SUCESSO.')
    st.sidebar.image('logo.png')
    st.title('CONTROLE DE FICHAS – CAPPTAR')
    if not query('SELECT id FROM capptar.usuarios LIMIT 1'):
        st.info('INICIALIZAÇÃO DO ADMINISTRADOR')
        with st.form('setup'):
            token=st.text_input('CÓDIGO DE INICIALIZAÇÃO',type='password')
            pwd=st.text_input('SENHA DO ADMINISTRADOR (MÍNIMO 12 CARACTERES)',type='password')
            if st.form_submit_button('CRIAR ADMINISTRADOR'):
                import hmac
                if not hmac.compare_digest(token.encode(),str(st.secrets['SETUP_TOKEN']).encode()) or len(pwd)<12: st.error('CÓDIGO OU SENHA INVÁLIDOS.'); return
                with conn() as c:
                    c.execute('LOCK TABLE capptar.usuarios IN EXCLUSIVE MODE')
                    if not c.execute('SELECT id FROM capptar.usuarios LIMIT 1').fetchone():
                        c.execute("INSERT INTO capptar.usuarios(nome,login,senha_hash,perfil) VALUES ('Administrador','admin',%s,'Administrador')",(ph.hash(pwd),))
                st.rerun()
        return
    if 'uid' not in st.session_state:
        with st.form('login'):
            login=st.text_input('USUÁRIO'); pwd=st.text_input('SENHA',type='password')
            if st.form_submit_button('ENTRAR'):
                rows=query('SELECT * FROM capptar.usuarios WHERE login=%s AND ativo',(login.strip().lower(),))
                if rows and verify(rows[0]['senha_hash'],pwd): st.session_state.uid=rows[0]['id']; st.rerun()
                st.error('CREDENCIAIS INVÁLIDAS.')
        return
    rows=query('SELECT id,nome,perfil FROM capptar.usuarios WHERE id=%s AND ativo',(st.session_state.uid,))
    if not rows: st.session_state.clear(); st.rerun()
    u=rows[0]; admin=u['perfil']=='Administrador'; finance=u['perfil']!='Operador'
    st.sidebar.write((u['nome']+' | '+u['perfil']).upper())
    pages=['Fichas','Relatórios']+(['Financeiro','Prestadores','Gestão de usuários','Histórico'] if admin else [])
    st.sidebar.divider()
    st.sidebar.caption('MENU PRINCIPAL')
    if st.session_state.get('nav_page') not in pages:
        st.session_state.nav_page=pages[0]
    icons={'Financeiro':':material/payments:','Prestadores':':material/groups:','Fichas':':material/folder_open:','Relatórios':':material/bar_chart:','Gestão de usuários':':material/group:','Histórico':':material/history:'}
    def navigate(target):
        st.session_state.nav_page=target
    for target in pages:
        st.sidebar.button(target.upper(),icon=icons[target],key='nav_'+target,
                          type='primary' if st.session_state.nav_page==target else 'secondary',
                          use_container_width=True,on_click=navigate,args=(target,))
    st.sidebar.divider()
    if st.sidebar.button('SAIR DO SISTEMA',icon=':material/logout:',use_container_width=True):
        st.session_state.clear(); st.rerun()
    page=st.session_state.nav_page
    if st.session_state.pop('fin_msg',None): st.success('OPERAÇÃO FINANCEIRA SALVA COM SUCESSO.')
    if page in ('Financeiro','Prestadores'):
        if not admin: st.error('ACESSO NÃO AUTORIZADO.'); return
        if page=='Financeiro': financeiro(u)
        else: prestadores(u)
        return
    if page=='Fichas':
        def open_new():
            st.session_state.ficha_mode='new'
            st.session_state.ficha_generation=st.session_state.get('ficha_generation',0)+1
            st.session_state.pop('found_id',None)
        st.button('CADASTRAR NOVA FICHA',icon=':material/add_circle:',type='primary',on_click=open_new,use_container_width=True)
        st.divider()
        st.subheader('CONSULTAR FICHA EXISTENTE')
        normalized=lambda v: str(v or '').strip().upper().replace('-','').replace(' ','')
        with st.form('plate_lookup'):
            search=st.text_input('PESQUISAR POR PLACA')
            lookup=st.form_submit_button('PESQUISAR')
        if lookup:
            st.session_state.ficha_mode='lookup'
            st.session_state.ficha_generation=st.session_state.get('ficha_generation',0)+1
            matches=query("SELECT id FROM capptar.fichas WHERE upper(replace(replace(btrim(placa),'-',''),' ',''))=%s",(normalized(search),)) if normalized(search) else []
            st.session_state.found_id=matches[0]['id'] if matches else None
        mode=st.session_state.get('ficha_mode','home')
        fid=st.session_state.get('found_id') if mode in ('lookup','edit','delete') else None
        rows=query('SELECT * FROM capptar.fichas WHERE id=%s',(fid,)) if fid else []
        old=rows[0] if rows else {}
        if mode in ('lookup','edit','delete'):
            if not old:
                st.warning('NENHUMA FICHA LOCALIZADA.'); return
            st.success('FICHA LOCALIZADA')
            st.dataframe(upper_frame([{FIELDS.get(k,k):old[k] for k in list(FIELDS)+['status']}]),hide_index=True)
            c1,c2=st.columns(2)
            if c1.button('ALTERAR FICHA',icon=':material/edit:',use_container_width=True):
                st.session_state.ficha_mode='edit'; st.session_state.ficha_generation=st.session_state.get('ficha_generation',0)+1; st.rerun()
            if admin and c2.button('EXCLUIR FICHA',icon=':material/delete:',use_container_width=True):
                st.session_state.ficha_mode='delete'; st.rerun()
            if mode=='delete':
                if not admin: return
                st.warning('ATENÇÃO: ESTA OPERAÇÃO EXCLUIRÁ DEFINITIVAMENTE A FICHA E TODOS OS REGISTROS FINANCEIROS VINCULADOS. DESEJA CONTINUAR?')
                if st.button('CANCELAR EXCLUSÃO'):
                    st.session_state.ficha_mode='lookup'; st.rerun()
                if st.button('CONFIRMAR EXCLUSÃO',type='primary'):
                    with conn() as c:
                        authorized=c.execute('SELECT id FROM capptar.usuarios WHERE id=%s AND ativo=true AND perfil=%s FOR SHARE',(u['id'],'Administrador')).fetchone()
                        if not authorized:
                            st.error('EXCLUSÃO PERMITIDA SOMENTE AO ADMINISTRADOR.'); return
                        locked=c.execute('SELECT id FROM capptar.fichas WHERE id=%s FOR UPDATE',(fid,)).fetchone()
                        if not locked:
                            st.warning('FICHA NÃO ENCONTRADA.'); return
                        removed=c.execute('DELETE FROM capptar.apreensoes WHERE ficha_id=%s',(fid,)).rowcount
                        c.execute('UPDATE capptar.historico SET ficha_id=NULL WHERE ficha_id=%s',(fid,))
                        c.execute('DELETE FROM capptar.fichas WHERE id=%s',(fid,))
                        audit(c,u['id'],f'EXCLUSÃO DA FICHA {fid} - REGISTROS FINANCEIROS EXCLUÍDOS: {removed}')
                    st.session_state.ficha_mode='home'; st.session_state.pop('found_id',None); st.session_state.deleted_ficha=True; st.rerun()
                return
        if mode not in ('new','edit'): return
        st.subheader('NOVA FICHA' if mode=='new' else 'ALTERAR FICHA')
        if st.button('CANCELAR'):
            st.session_state.ficha_mode='home' if mode=='new' else 'lookup'; st.rerun()
        prefix=f"ficha_{st.session_state.get('ficha_generation',0)}_{fid}"
        with st.container(key=prefix):
            plate_col, lookup_col = st.columns([2,1])
            plate = plate_col.text_input('PLACA',value=str(old.get('placa') or '').upper(),key=f'{prefix}_placa')
            if lookup_col.button('CONSULTAR PLACA',key=f'{prefix}_falcon',use_container_width=True):
                try:
                    with st.spinner('CONSULTANDO FALCON...'):
                        dados = consultar_falcon(plate)
                    for k,v in dados.items():
                        if v: st.session_state[f'{prefix}_{k}'] = v
                    st.success('DADOS LOCALIZADOS. CONFIRA ANTES DE SALVAR.')
                except ValueError as exc:
                    st.warning(str(exc).replace("`", "").replace("<", "").replace(">", ""))
                except Exception:
                    st.warning('NÃO FOI POSSÍVEL CONSULTAR A FALCON. PREENCHA MANUALMENTE.')
            st.caption('ANO: FABRICAÇÃO/MODELO (EX.: 2020/2021). CONSULTA OPCIONAL.')
            cols=st.columns(3)
            vals={'placa':plate}
            for i,(k,label) in enumerate((k,label) for k,label in FIELDS.items() if k not in RADARS and k not in ('placa','observacoes','forma_captacao')):
                key=f'{prefix}_{k}'
                if key not in st.session_state: st.session_state[key]=str(old.get(k) or '').upper()
                vals[k]=cols[i%3].text_input(label.upper(),key=key)
            vals['observacoes']=st.text_area('OBSERVAÇÕES (OPCIONAL)',value=str(old.get('observacoes') or ''),key=f'{prefix}_observacoes',height=120)
            current_captacao=old.get('forma_captacao')
            vals['forma_captacao']=st.radio('FORMA DE CAPTAÇÃO *',CAPTACAO,index=CAPTACAO.index(current_captacao) if current_captacao in CAPTACAO else None,horizontal=True,key=f'{prefix}_forma_captacao')
            radar_cols=st.columns(2)
            for i,k in enumerate(RADARS):
                options=['SIM','NÃO']
                current=old.get(k)
                vals[k]=radar_cols[i].radio(FIELDS[k].upper()+' *',options,index=options.index(current) if current in options else None,horizontal=True,key=f'{prefix}_{k}')
            s=st.selectbox('STATUS',STATUS,index=STATUS.index(old.get('status','Não localizado')),key=f'{prefix}_status',format_func=str.upper)
            existing=query(('SELECT *' if finance else 'SELECT id')+' FROM capptar.apreensoes WHERE ficha_id=%s',(fid,)) if fid else []
            prior=existing[0] if existing else None
            record=s=='Apreendido' and not prior
            edit=False
            if prior:
                st.info('APREENSÃO JÁ REGISTRADA.')
                if finance: edit=st.checkbox('EDITAR VALORES',key=f'{prefix}_edit')
            if record and not finance: st.warning('SOLICITE A UM SUPERVISOR O REGISTRO DA APREENSÃO.')
            if finance and (record or edit):
                st.subheader('REGISTRO DE APREENSÃO')
                d=st.date_input('DATA DA APREENSÃO',prior['data_apreensao'] if prior else date.today(),format='DD/MM/YYYY',key=f'{prefix}_date',disabled=edit)
                amounts=[st.number_input(label,min_value=0.0,value=float(prior[k]) if prior else 0.0,step=0.01,format='%.2f',key=f'{prefix}_{k}') for k,label in zip(MONEY,['HONORÁRIOS','ESTADIAS','REMOÇÃO','EXTRA','CHAVEIRO','OUTROS'])]
                st.write('TOTAL: R$ '+f'{sum(amounts):,.2f}'.replace(',','X').replace('.',',').replace('X','.'))
            if st.button('SALVAR FICHA',disabled=record and not finance):
                if any(vals[k] not in ('SIM','NÃO') for k in RADARS):
                    st.error('RESPONDA RADAR INTERNO E RADAR EXTERNO.'); return
                if vals['forma_captacao'] not in CAPTACAO:
                    st.error('RESPONDA A FORMA DE CAPTAÇÃO.'); return
                vals={k:vals[k].strip().upper() for k in FIELDS}
                vals['placa']=vals['placa'].replace('-','').replace(' ','')
                if prior and vals['placa'] != str(old['placa']).strip().upper().replace('-','').replace(' ',''): st.error('NÃO É POSSÍVEL ALTERAR A PLACA DE UMA FICHA COM APREENSÃO.'); return
                if not vals['placa'] or not vals['codigo_controle']: st.error('PLACA E CÓDIGO SÃO OBRIGATÓRIOS.'); return
                with conn() as c:
                    if fid is None:
                        new=c.execute('INSERT INTO capptar.fichas ('+','.join(FIELDS)+',status,criado_por) VALUES ('+','.join(['%s']*(len(FIELDS)+2))+') RETURNING id',(*(vals[k] for k in FIELDS),s,u['id'])).fetchone()['id']
                    else:
                        result=c.execute('UPDATE capptar.fichas SET '+','.join(k+'=%s' for k in FIELDS)+',status=%s,atualizado_em=now() WHERE id=%s AND atualizado_em=%s RETURNING id',(*(vals[k] for k in FIELDS),s,fid,old['atualizado_em'])).fetchone()
                        if not result: st.error('FICHA ALTERADA POR OUTRO USUÁRIO. RECARREGUE.'); return
                        new=fid
                    if record: c.execute('INSERT INTO capptar.apreensoes(ficha_id,data_apreensao,honorarios,estadias,remocao,extra,chaveiro,outros) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)',(new,d,*amounts))
                    if edit: c.execute('UPDATE capptar.apreensoes SET honorarios=%s,estadias=%s,remocao=%s,extra=%s,chaveiro=%s,outros=%s WHERE ficha_id=%s',(*amounts,new))
                    audit(c,u['id'],'EDIÇÃO DE VALORES' if edit else ('CADASTRO' if fid is None else 'EDIÇÃO'),new)
                st.session_state.saved_ficha=True
                if fid is None:
                    st.session_state.reset_ficha=True
                    st.session_state.ficha_mode='new'
                else:
                    st.session_state.ficha_mode='lookup'
                st.rerun()
    elif page=='Relatórios':
        kind=st.radio('TIPO',['Fichas','Financeiro de apreensões'] if finance else ['Fichas'],horizontal=True,format_func=str.upper,key='report_finance' if finance else 'report_operator')
        if kind!='Fichas' and not finance:
            st.error('ACESSO NÃO AUTORIZADO.'); return
        data=query('SELECT f.* FROM capptar.fichas f' if kind=='Fichas' else 'SELECT f.*,a.data_apreensao,a.honorarios,a.estadias,a.remocao,a.extra,a.chaveiro,a.outros,(a.honorarios+a.estadias+a.remocao+a.extra+a.chaveiro+a.outros) AS total FROM capptar.fichas f JOIN capptar.apreensoes a ON a.ficha_id=f.id')
        for k in ['status','assessoria','banco']:
            selected=st.selectbox(k.upper(),['Todos']+sorted({r[k] for r in data if r[k]})); data=[r for r in data if selected=='Todos' or r[k]==selected]
        if st.checkbox('FILTRAR POR PERÍODO'):
            start=st.date_input('DE',date.today().replace(day=1)); end=st.date_input('ATÉ',date.today()); data=[r for r in data if start <= (r['criado_em'].date() if kind=='Fichas' else r['data_apreensao']) <= end]
        df=pd.DataFrame(data); st.dataframe(upper_frame(data),hide_index=True); st.write(f'{len(df)} REGISTROS')
        if 'total' in df: st.metric('TOTAL',f'R$ {df.total.sum():.2f}')
        safe=df.copy()
        for k in safe.columns: safe[k]=safe[k].map(lambda v:"'"+v if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')) else v)
        st.download_button('EXPORTAR CSV',safe.to_csv(index=False,sep=';').encode('utf-8-sig'),'relatorio.csv')
    elif page=='Gestão de usuários':
        if not admin:
            st.error('ACESSO NÃO AUTORIZADO.'); return
        if st.session_state.pop('password_changed',False):
            st.success('SENHA ALTERADA COM SUCESSO.')
        users=query('SELECT id,nome,login,perfil,ativo FROM capptar.usuarios ORDER BY login'); st.dataframe(upper_frame(users),hide_index=True)
        uid=st.selectbox('USUÁRIO',[None]+[r['id'] for r in users],format_func=lambda x:'NOVO USUÁRIO' if x is None else next(r['login'].upper() for r in users if r['id']==x)); old=next((r for r in users if r['id']==uid),{})
        with st.form(f'user{uid}'):
            name=st.text_input('NOME',old.get('nome','').upper()); login=st.text_input('LOGIN',old.get('login','')); roles=['Administrador','Supervisor','Operador']; role=st.selectbox('PERFIL',roles,index=roles.index(old.get('perfil','Operador')),format_func=str.upper); active=st.checkbox('ATIVO',old.get('ativo',True))
            pwd=st.text_input('SENHA (MÍNIMO 12 CARACTERES)',type='password') if uid is None else ''
            if st.form_submit_button('SALVAR USUÁRIO'):
                if not name.strip() or not login.strip() or (uid is None and len(pwd)<12) or (uid==u['id'] and (not active or role!='Administrador')): st.error('DADOS INVÁLIDOS OU ALTERAÇÃO DO PRÓPRIO ACESSO.'); return
                with conn() as c:
                    if uid:
                        c.execute('UPDATE capptar.usuarios SET nome=%s,login=%s,perfil=%s,ativo=%s WHERE id=%s',(name.strip().upper(),login.strip().lower(),role,active,uid))
                    else: c.execute('INSERT INTO capptar.usuarios(nome,login,perfil,ativo,senha_hash) VALUES (%s,%s,%s,%s,%s)',(name.strip().upper(),login.strip().lower(),role,active,ph.hash(pwd)))
                    audit(c,u['id'],'Gestão de usuário')
                st.rerun()
        if uid is not None:
            st.divider()
            st.subheader('ALTERAR SENHA DO USUÁRIO')
            with st.form(f'password_reset_{uid}',clear_on_submit=True):
                new_pwd=st.text_input('NOVA SENHA (MÍNIMO 12 CARACTERES)',type='password')
                confirm=st.text_input('CONFIRMAR NOVA SENHA',type='password')
                if st.form_submit_button('ALTERAR SENHA'):
                    if len(new_pwd)<12 or new_pwd!=confirm:
                        st.error('A SENHA DEVE TER NO MÍNIMO 12 CARACTERES E AS SENHAS DEVEM SER IGUAIS.'); return
                    with conn() as c:
                        actor=c.execute('SELECT perfil,ativo FROM capptar.usuarios WHERE id=%s FOR UPDATE',(u['id'],)).fetchone()
                        if not actor or not actor['ativo'] or actor['perfil']!='Administrador':
                            st.error('ACESSO NÃO AUTORIZADO.'); return
                        target=c.execute('UPDATE capptar.usuarios SET senha_hash=%s WHERE id=%s RETURNING id',(ph.hash(new_pwd),uid)).fetchone()
                        if not target:
                            st.error('USUÁRIO NÃO ENCONTRADO.'); return
                        audit(c,u['id'],f'ALTERAÇÃO DE SENHA - USUÁRIO ID {uid}')
                    st.session_state.password_changed=True
                    st.rerun()
    else: st.dataframe(upper_frame(query('SELECT h.*,u.login FROM capptar.historico h LEFT JOIN capptar.usuarios u ON u.id=h.usuario_id ORDER BY h.id DESC')),hide_index=True)
try: main()
except Exception as exc:
    import logging
    # Never log raw exception messages: they may contain credentials or data.
    state = getattr(exc, 'sqlstate', None)
    logging.error('CAPPTAR: TIPO=%s SQLSTATE=%s', type(exc).__name__, state)
    st.error('NÃO FOI POSSÍVEL CONCLUIR A OPERAÇÃO.')
    if isinstance(exc, psycopg.OperationalError):
        msg = str(exc).lower()
        if 'password authentication failed' in msg or 'authentication failed' in msg:
            hint = 'Autenticação do banco recusada. Confira usuário e senha na URI.'
        elif 'tenant or user not found' in msg:
            hint = 'Projeto ou usuário não reconhecido pelo pooler.'
        elif 'translate host' in msg or 'name or service not known' in msg:
            hint = 'Servidor não encontrado. Confira o host da URI.'
        elif 'timeout' in msg or 'timed out' in msg:
            hint = 'Tempo de conexão excedido.'
        else:
            hint = 'Falha de conexão PostgreSQL. Confira a URI do Session pooler.'
    elif isinstance(exc, KeyError) or type(exc).__name__ == 'StreamlitSecretNotFoundError':
        hint = 'Confira as chaves DATABASE_URL e SETUP_TOKEN nos Secrets.'
    elif isinstance(exc, psycopg.ProgrammingError):
        hint = 'Falha de configuração ou consulta PostgreSQL.'
    elif state == '23505':
        hint = 'PLACA OU REGISTRO DE APREENSÃO JÁ EXISTENTE.'
    else:
        hint = 'Falha interna. Consulte o código de diagnóstico.'
    st.warning(hint.upper())
    st.caption(f'Diagnóstico: {type(exc).__name__} | SQLSTATE: {state or "indisponível"}')
