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

def main():
    st.sidebar.image('logo.png')
    st.title('Controle de Fichas – Capptar')
    if not query('SELECT id FROM capptar.usuarios LIMIT 1'):
        st.info('Inicialização do administrador')
        with st.form('setup'):
            token=st.text_input('Código de inicialização',type='password')
            pwd=st.text_input('Senha do administrador (mínimo 12 caracteres)',type='password')
            if st.form_submit_button('Criar administrador'):
                import hmac
                if not hmac.compare_digest(token.encode(),str(st.secrets['SETUP_TOKEN']).encode()) or len(pwd)<12: st.error('Código ou senha inválidos.'); return
                with conn() as c:
                    c.execute('LOCK TABLE capptar.usuarios IN EXCLUSIVE MODE')
                    if not c.execute('SELECT id FROM capptar.usuarios LIMIT 1').fetchone():
                        c.execute("INSERT INTO capptar.usuarios(nome,login,senha_hash,perfil) VALUES ('Administrador','admin',%s,'Administrador')",(ph.hash(pwd),))
                st.rerun()
        return
    if 'uid' not in st.session_state:
        with st.form('login'):
            login=st.text_input('Usuário'); pwd=st.text_input('Senha',type='password')
            if st.form_submit_button('Entrar'):
                rows=query('SELECT * FROM capptar.usuarios WHERE login=%s AND ativo',(login.strip().lower(),))
                if rows and verify(rows[0]['senha_hash'],pwd): st.session_state.uid=rows[0]['id']; st.rerun()
                st.error('Credenciais inválidas.')
        return
    rows=query('SELECT id,nome,perfil FROM capptar.usuarios WHERE id=%s AND ativo',(st.session_state.uid,))
    if not rows: st.session_state.clear(); st.rerun()
    u=rows[0]; admin=u['perfil']=='Administrador'; finance=u['perfil']!='Operador'
    st.sidebar.write(u['nome']+' | '+u['perfil'])
    if st.sidebar.button('Sair'): st.session_state.clear(); st.rerun()
    pages=['Fichas']+(['Relatórios'] if finance else [])+(['Gestão de usuários','Histórico'] if admin else [])
    page=st.sidebar.radio('Menu',pages)
    if page=='Fichas':
        search=st.text_input('Pesquisar placa, nome ou código')
        status=st.selectbox('Filtrar status',['Todos']+STATUS)
        data=query('SELECT * FROM capptar.fichas ORDER BY id DESC')
        data=[r for r in data if (status=='Todos' or r['status']==status) and any(search.casefold() in str(r[k] or '').casefold() for k in ['placa','nome','codigo_controle'])]
        st.write(f'{len(data)} ficha(s)')
        st.dataframe(pd.DataFrame([{FIELDS.get(k,k):r[k] for k in list(FIELDS)+['status']} for r in data]),hide_index=True)
        choices={r['id']:r for r in data}; fid=st.selectbox('Selecionar ficha',[None]+list(choices),format_func=lambda x:'Nova ficha' if x is None else choices[x]['codigo_controle']+' | '+choices[x]['placa'])
        old=choices.get(fid,{})
        with st.container(key=f'ficha_{fid}'):
            cols=st.columns(3); vals={k:cols[i%3].text_input(label,value=old.get(k) or '',key=f'{fid}_{k}') for i,(k,label) in enumerate(FIELDS.items())}
            s=st.selectbox('Status',STATUS,index=STATUS.index(old.get('status','Não localizado')),key=f'{fid}_status')
            record=s=='Apreendido' and old.get('status')!='Apreendido'
            if finance and s=='Apreendido' and not record: record=st.checkbox('Registrar nova apreensão')
            if record and not finance: st.warning('Solicite a um supervisor o registro da apreensão.')
            if record and finance:
                st.subheader('Registro de apreensão'); d=st.date_input('Data da apreensão',date.today()); amounts=[st.number_input(k.capitalize(),min_value=0.0,step=0.01,format='%.2f') for k in MONEY]; st.write(f'Total: R$ {sum(amounts):.2f}')
            if st.button('Salvar ficha',disabled=record and not finance):
                vals['placa']=vals['placa'].strip().upper(); vals['codigo_controle']=vals['codigo_controle'].strip()
                if not vals['placa'] or not vals['codigo_controle']: st.error('Placa e código são obrigatórios.'); return
                with conn() as c:
                    if fid is None:
                        new=c.execute('INSERT INTO capptar.fichas ('+','.join(FIELDS)+',status,criado_por) VALUES ('+','.join(['%s']*11)+') RETURNING id',(*vals.values(),s,u['id'])).fetchone()['id']
                    else:
                        result=c.execute('UPDATE capptar.fichas SET '+','.join(k+'=%s' for k in FIELDS)+',status=%s,atualizado_em=now() WHERE id=%s AND atualizado_em=%s RETURNING id',(*vals.values(),s,fid,old['atualizado_em'])).fetchone()
                        if not result: st.error('Ficha alterada por outro usuário. Recarregue.'); return
                        new=fid
                    if record: c.execute('INSERT INTO capptar.apreensoes(ficha_id,data_apreensao,honorarios,remocao,extra,chaveiro,outros) VALUES (%s,%s,%s,%s,%s,%s,%s)',(new,d,*amounts))
                    audit(c,u['id'],'Cadastro' if fid is None else 'Edição',new)
                st.success('Ficha salva.'); st.rerun()
            if admin and fid and st.checkbox('Confirmar exclusão da ficha') and st.button('Excluir ficha'):
                with conn() as c:
                    c.execute('UPDATE capptar.historico SET ficha_id=NULL WHERE ficha_id=%s',(fid,)); c.execute('DELETE FROM capptar.apreensoes WHERE ficha_id=%s',(fid,)); c.execute('DELETE FROM capptar.fichas WHERE id=%s',(fid,)); audit(c,u['id'],f'Exclusão da ficha {fid}')
                st.rerun()
    elif page=='Relatórios':
        kind=st.radio('Tipo',['Fichas','Financeiro de apreensões'],horizontal=True)
        data=query('SELECT f.* FROM capptar.fichas f' if kind=='Fichas' else 'SELECT f.*,a.data_apreensao,a.honorarios,a.remocao,a.extra,a.chaveiro,a.outros,(a.honorarios+a.remocao+a.extra+a.chaveiro+a.outros) AS total FROM capptar.fichas f JOIN capptar.apreensoes a ON a.ficha_id=f.id')
        for k in ['status','assessoria','banco']:
            selected=st.selectbox(k.capitalize(),['Todos']+sorted({r[k] for r in data if r[k]})); data=[r for r in data if selected=='Todos' or r[k]==selected]
        if st.checkbox('Filtrar por período'):
            start=st.date_input('De',date.today().replace(day=1)); end=st.date_input('Até',date.today()); data=[r for r in data if start <= (r['criado_em'].date() if kind=='Fichas' else r['data_apreensao']) <= end]
        df=pd.DataFrame(data); st.dataframe(df,hide_index=True); st.write(f'{len(df)} registros')
        if 'total' in df: st.metric('Total',f'R$ {df.total.sum():.2f}')
        safe=df.copy()
        for k in safe.columns: safe[k]=safe[k].map(lambda v:"'"+v if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')) else v)
        st.download_button('Exportar CSV',safe.to_csv(index=False,sep=';').encode('utf-8-sig'),'relatorio.csv')
    elif page=='Gestão de usuários':
        users=query('SELECT id,nome,login,perfil,ativo FROM capptar.usuarios ORDER BY login'); st.dataframe(users,hide_index=True)
        uid=st.selectbox('Usuário',[None]+[r['id'] for r in users],format_func=lambda x:'Novo usuário' if x is None else next(r['login'] for r in users if r['id']==x)); old=next((r for r in users if r['id']==uid),{})
        with st.form(f'user{uid}'):
            name=st.text_input('Nome',old.get('nome','')); login=st.text_input('Login',old.get('login','')); roles=['Administrador','Supervisor','Operador']; role=st.selectbox('Perfil',roles,index=roles.index(old.get('perfil','Operador'))); active=st.checkbox('Ativo',old.get('ativo',True)); pwd=st.text_input('Nova senha (mínimo 12 caracteres)',type='password')
            if st.form_submit_button('Salvar usuário'):
                if not name.strip() or not login.strip() or ((not uid or pwd) and len(pwd)<12) or (uid==u['id'] and (not active or role!='Administrador')): st.error('Dados inválidos ou alteração do próprio acesso.'); return
                with conn() as c:
                    if uid:
                        c.execute('UPDATE capptar.usuarios SET nome=%s,login=%s,perfil=%s,ativo=%s WHERE id=%s',(name,login.strip().lower(),role,active,uid))
                        if pwd: c.execute('UPDATE capptar.usuarios SET senha_hash=%s WHERE id=%s',(ph.hash(pwd),uid))
                    else: c.execute('INSERT INTO capptar.usuarios(nome,login,perfil,ativo,senha_hash) VALUES (%s,%s,%s,%s,%s)',(name,login.strip().lower(),role,active,ph.hash(pwd)))
                    audit(c,u['id'],'Gestão de usuário')
                st.rerun()
    else: st.dataframe(query('SELECT h.*,u.login FROM capptar.historico h LEFT JOIN capptar.usuarios u ON u.id=h.usuario_id ORDER BY h.id DESC'),hide_index=True)
try: main()
except Exception as exc:
    import logging
    # Never log raw exception messages: they may contain credentials or data.
    state = getattr(exc, 'sqlstate', None)
    logging.error('Capptar: tipo=%s SQLSTATE=%s', type(exc).__name__, state)
    st.error('Não foi possível concluir a operação.')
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
    else:
        hint = 'Falha interna. Consulte o código de diagnóstico.'
    st.warning(hint)
    st.caption(f'Diagnóstico: {type(exc).__name__} | SQLSTATE: {state or "indisponível"}')
