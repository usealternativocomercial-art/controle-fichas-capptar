import streamlit as st
import psycopg
from psycopg.rows import dict_row
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from datetime import date
import pandas as pd

st.set_page_config(page_title='Capptar | Controle de Fichas', layout='wide')
ph=PasswordHasher()
STATUS=['Localizado','Não localizado','Aguardando mandado','Pedir mandado','Apreendido','Restituído','Removido']
FIELDS={'marca':'Marca','modelo':'Modelo','ano':'Ano','cor':'Cor','placa':'Placa','assessoria':'Assessoria','banco':'Banco','nome':'Nome','codigo_controle':'Código do controle'}
FIELDS.update({'radar_interno':'Radar interno','radar_externo':'Radar externo'})
RADARS=('radar_interno','radar_externo')
MONEY=['honorarios','remocao','extra','chaveiro','outros']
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
    pages=['Fichas','Relatórios']+(['Gestão de usuários','Histórico'] if admin else [])
    st.sidebar.divider()
    st.sidebar.caption('MENU PRINCIPAL')
    if st.session_state.get('nav_page') not in pages:
        st.session_state.nav_page=pages[0]
    icons={'Fichas':':material/folder_open:','Relatórios':':material/bar_chart:','Gestão de usuários':':material/group:','Histórico':':material/history:'}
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
            cols=st.columns(3); vals={k:cols[i%3].text_input(label.upper(),value=str(old.get(k) or '').upper(),key=f'{prefix}_{k}') for i,(k,label) in enumerate((k,label) for k,label in FIELDS.items() if k not in RADARS)}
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
                amounts=[st.number_input(label,min_value=0.0,value=float(prior[k]) if prior else 0.0,step=0.01,format='%.2f',key=f'{prefix}_{k}') for k,label in zip(MONEY,['HONORÁRIOS','REMOÇÃO','EXTRA','CHAVEIRO','OUTROS'])]
                st.write('TOTAL: R$ '+f'{sum(amounts):,.2f}'.replace(',','X').replace('.',',').replace('X','.'))
            if st.button('SALVAR FICHA',disabled=record and not finance):
                if any(vals[k] not in ('SIM','NÃO') for k in RADARS):
                    st.error('RESPONDA RADAR INTERNO E RADAR EXTERNO.'); return
                vals={k:vals[k].strip().upper() for k in FIELDS}
                vals['placa']=vals['placa'].replace('-','').replace(' ','')
                if prior and vals['placa'] != str(old['placa']).strip().upper().replace('-','').replace(' ',''): st.error('NÃO É POSSÍVEL ALTERAR A PLACA DE UMA FICHA COM APREENSÃO.'); return
                if not vals['placa'] or not vals['codigo_controle']: st.error('PLACA E CÓDIGO SÃO OBRIGATÓRIOS.'); return
                with conn() as c:
                    if fid is None:
                        new=c.execute('INSERT INTO capptar.fichas ('+','.join(FIELDS)+',status,criado_por) VALUES ('+','.join(['%s']*(len(FIELDS)+2))+') RETURNING id',(*vals.values(),s,u['id'])).fetchone()['id']
                    else:
                        result=c.execute('UPDATE capptar.fichas SET '+','.join(k+'=%s' for k in FIELDS)+',status=%s,atualizado_em=now() WHERE id=%s AND atualizado_em=%s RETURNING id',(*vals.values(),s,fid,old['atualizado_em'])).fetchone()
                        if not result: st.error('FICHA ALTERADA POR OUTRO USUÁRIO. RECARREGUE.'); return
                        new=fid
                    if record: c.execute('INSERT INTO capptar.apreensoes(ficha_id,data_apreensao,honorarios,remocao,extra,chaveiro,outros) VALUES (%s,%s,%s,%s,%s,%s,%s)',(new,d,*amounts))
                    if edit: c.execute('UPDATE capptar.apreensoes SET honorarios=%s,remocao=%s,extra=%s,chaveiro=%s,outros=%s WHERE ficha_id=%s',(*amounts,new))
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
        data=query('SELECT f.* FROM capptar.fichas f' if kind=='Fichas' else 'SELECT f.*,a.data_apreensao,a.honorarios,a.remocao,a.extra,a.chaveiro,a.outros,(a.honorarios+a.remocao+a.extra+a.chaveiro+a.outros) AS total FROM capptar.fichas f JOIN capptar.apreensoes a ON a.ficha_id=f.id')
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
