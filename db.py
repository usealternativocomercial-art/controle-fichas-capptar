"""Persistência e regras de negócio do Sistema de Locação de Veículos V4."""
from __future__ import annotations
import contextlib
import datetime as dt
import hashlib
import json
import hmac
import os
import re
import secrets
import sqlite3
import time
from decimal import Decimal, ROUND_HALF_UP
from calendar import monthrange

VERSAO_MODULO = "4.0"
from oleo import TIPOS_VEICULO, STATUS_OLEO, RESPONSAVEIS, situacao_oleo, km_valido

class ErroValidacao(Exception):
    pass

def caixa(v):
    return str(v or '').strip().upper()

def digitos(v):
    return re.sub(r'\D', '', str(v or ''))

def placa_normalizada(v):
    return re.sub(r'[^A-Z0-9]', '', caixa(v))

def centavos(v):
    return int((Decimal(str(v)) * 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))

def moeda(v):
    return 'R$ ' + f'{(v or 0) / 100:,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')

def br(v):
    if not v:
        return ''
    return dt.date.fromisoformat(str(v)[:10]).strftime('%d/%m/%Y')

def hoje():
    from zoneinfo import ZoneInfo
    return dt.datetime.now(ZoneInfo('America/Sao_Paulo')).date()

def data_periodo(data, modalidade, n):
    if modalidade == 'DIÁRIA':
        return data + dt.timedelta(days=n)
    if modalidade == 'SEMANAL':
        return data + dt.timedelta(weeks=n)
    if modalidade != 'MENSAL':
        raise ErroValidacao('MODALIDADE INVÁLIDA.')
    ano, mes0 = divmod(data.year * 12 + data.month - 1 + n, 12)
    mes = mes0 + 1
    return dt.date(ano, mes, min(data.day, monthrange(ano, mes)[1]))

def senha_hash(senha):
    salt = secrets.token_bytes(16)
    valor = hashlib.pbkdf2_hmac('sha256', senha.encode(), salt, 600_000)
    return f'pbkdf2_sha256$600000${salt.hex()}${valor.hex()}'

def senha_confere(senha, salva):
    try:
        algoritmo, n, salt, hash_salvo = salva.split('$')
        if algoritmo != 'pbkdf2_sha256':
            return False
        valor = hashlib.pbkdf2_hmac('sha256', senha.encode(), bytes.fromhex(salt), int(n))
        return hmac.compare_digest(valor.hex(), hash_salvo)
    except (ValueError, AttributeError, TypeError):
        return False

class Database:
    def __init__(self, url=None):
        self.url = url or 'sqlite:///locadora.db'
        self.pg = self.url.startswith(('postgresql://', 'postgres://'))
        if not self.pg and not self.url.startswith('sqlite:///'):
            raise ErroValidacao('DATABASE_URL NÃO RECONHECIDA.')
        self.path = self.url.removeprefix('sqlite:///') if not self.pg else None

    @contextlib.contextmanager
    def con(self, write=False):
        if self.pg:
            import psycopg
            from psycopg.rows import dict_row
            conn = psycopg.connect(self.url, row_factory=dict_row, connect_timeout=12)
        else:
            conn = sqlite3.connect(self.path, timeout=15)
            conn.row_factory = sqlite3.Row
            conn.execute('PRAGMA foreign_keys = ON')
            conn.execute('PRAGMA busy_timeout=15000')
            if write:
                conn.execute('BEGIN IMMEDIATE')
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def q(self, con, sql, args=()):
        return con.execute(sql.replace('?', '%s') if self.pg else sql, args)

    def rows(self, con, sql, args=()):
        return [dict(x) for x in self.q(con, sql, args).fetchall()]

    def one(self, con, sql, args=()):
        r = self.q(con, sql, args).fetchone()
        return dict(r) if r is not None else None

    def read(self, sql, args=()):
        with self.con() as c:
            return self.rows(c, sql, args)

    def first(self, sql, args=()):
        with self.con() as c:
            return self.one(c, sql, args)

    def insert(self, con, tabela, dados):
        colunas = ','.join(dados)
        qs = ','.join('?' for _ in dados)
        row = self.q(con, f'INSERT INTO {tabela} ({colunas}) VALUES ({qs}) RETURNING id', tuple(dados.values())).fetchone()
        return int(row['id'])

    def update(self, con, tabela, id_, dados):
        self.q(con, f'UPDATE {tabela} SET ' + ','.join(k+'=?' for k in dados) + ' WHERE id=?', (*dados.values(), id_))

    def lock(self, con, tabela, id_):
        return self.one(con, f'SELECT * FROM {tabela} WHERE id=?' + (' FOR UPDATE' if self.pg else ''), (id_,))

    def audit(self, con, usuario, acao, detalhe):
        self.insert(con, 'auditoria', dict(usuario=usuario, acao=acao, detalhe=detalhe, criado_em=dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')))

    def iniciar(self):
        pk = 'BIGSERIAL PRIMARY KEY' if self.pg else 'INTEGER PRIMARY KEY AUTOINCREMENT'
        fk = 'BIGINT' if self.pg else 'INTEGER'
        binario = 'BYTEA' if self.pg else 'BLOB'
        schema = [
          f'''CREATE TABLE IF NOT EXISTS usuarios (id {pk}, usuario TEXT NOT NULL UNIQUE, nome TEXT NOT NULL, senha TEXT NOT NULL, perfil TEXT NOT NULL CHECK(perfil IN ('ADMINISTRADOR','OPERADOR')), ativo INTEGER NOT NULL DEFAULT 1, falhas_login INTEGER NOT NULL DEFAULT 0, bloqueado_ate BIGINT NOT NULL DEFAULT 0)''',
          f'''CREATE TABLE IF NOT EXISTS clientes (id {pk}, nome TEXT NOT NULL, cpf TEXT NOT NULL UNIQUE, telefone TEXT NOT NULL, email TEXT, endereco TEXT, cnh TEXT, validade_cnh TEXT, observacoes TEXT, ativo INTEGER NOT NULL DEFAULT 1)''',
          f'''CREATE TABLE IF NOT EXISTS motos (id {pk}, placa TEXT NOT NULL UNIQUE, marca TEXT NOT NULL, modelo TEXT NOT NULL, ano INTEGER NOT NULL, cor TEXT, renavam TEXT, chassi TEXT, km INTEGER NOT NULL DEFAULT 0, observacoes TEXT, ativo INTEGER NOT NULL DEFAULT 1)''',
          f'''CREATE TABLE IF NOT EXISTS locacoes (id {pk}, cliente_id {fk} NOT NULL REFERENCES clientes(id), moto_id {fk} NOT NULL REFERENCES motos(id), inicio TEXT NOT NULL, previsao_fim TEXT, fim TEXT, modalidade TEXT NOT NULL, valor INTEGER NOT NULL CHECK(valor>0), caucao INTEGER NOT NULL DEFAULT 0, vencimento_inicial TEXT NOT NULL, km_saida INTEGER NOT NULL, km_retorno INTEGER, observacoes TEXT, status TEXT NOT NULL CHECK(status IN ('ATIVA','ENCERRADA','CANCELADA')))''',
          f'''CREATE TABLE IF NOT EXISTS parcelas (id {pk}, locacao_id {fk} NOT NULL REFERENCES locacoes(id), numero INTEGER NOT NULL, vencimento TEXT NOT NULL, valor INTEGER NOT NULL CHECK(valor>0), cancelada INTEGER NOT NULL DEFAULT 0, UNIQUE(locacao_id,numero))''',
          f'''CREATE TABLE IF NOT EXISTS pagamentos (id {pk}, parcela_id {fk} NOT NULL REFERENCES parcelas(id), data TEXT NOT NULL, valor INTEGER NOT NULL CHECK(valor>0), forma TEXT NOT NULL, observacoes TEXT, usuario TEXT NOT NULL, estornado INTEGER NOT NULL DEFAULT 0)''',
          f'''CREATE TABLE IF NOT EXISTS manutencoes (id {pk}, moto_id {fk} NOT NULL REFERENCES motos(id), abertura TEXT NOT NULL, fechamento TEXT, km INTEGER NOT NULL, descricao TEXT NOT NULL, fornecedor TEXT, custo INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL CHECK(status IN ('ABERTA','CONCLUÍDA')), bloqueia INTEGER NOT NULL DEFAULT 1)''',
          f'''CREATE TABLE IF NOT EXISTS multas (id {pk}, moto_id {fk} NOT NULL REFERENCES motos(id), locacao_id {fk} REFERENCES locacoes(id), data_infracao TEXT NOT NULL, vencimento TEXT, protocolo TEXT, descricao TEXT NOT NULL, valor INTEGER NOT NULL CHECK(valor>0), valor_pago INTEGER NOT NULL DEFAULT 0, data_pagamento TEXT, reembolso INTEGER NOT NULL DEFAULT 0, data_reembolso TEXT, observacoes TEXT)''',
          f'''CREATE TABLE IF NOT EXISTS auditoria (id {pk}, usuario TEXT NOT NULL, acao TEXT NOT NULL, detalhe TEXT NOT NULL, criado_em TEXT NOT NULL)''',
          "CREATE UNIQUE INDEX IF NOT EXISTS ux_locacao_ativa_moto ON locacoes(moto_id) WHERE status='ATIVA'",
          'CREATE INDEX IF NOT EXISTS ix_parcelas_vencimento ON parcelas(vencimento)',
          'CREATE INDEX IF NOT EXISTS ix_pagamentos_parcela ON pagamentos(parcela_id)',
          'CREATE INDEX IF NOT EXISTS ix_manutencoes_moto ON manutencoes(moto_id)',
          f'''CREATE TABLE IF NOT EXISTS vistorias (id {pk}, moto_id {fk} NOT NULL REFERENCES motos(id), locacao_id {fk} REFERENCES locacoes(id), placa_registro TEXT NOT NULL, moto_registro TEXT NOT NULL, locatario_registro TEXT NOT NULL DEFAULT '', data TEXT NOT NULL, hora TEXT NOT NULL, tipo TEXT NOT NULL CHECK(tipo IN ('RETIRADA','SEMANAL','MENSAL','DEVOLUÇÃO')), km INTEGER NOT NULL CHECK(km>=0), combustivel TEXT NOT NULL, checklist TEXT NOT NULL, avarias TEXT NOT NULL DEFAULT '', observacoes TEXT NOT NULL DEFAULT '', resultado TEXT NOT NULL, responsavel TEXT NOT NULL, criado_em TEXT NOT NULL)''',
          f'''CREATE TABLE IF NOT EXISTS vistoria_anexos (id {pk}, vistoria_id {fk} NOT NULL REFERENCES vistorias(id), nome TEXT NOT NULL, tipo TEXT NOT NULL CHECK(tipo IN ('FOTO','VÍDEO')), mime TEXT NOT NULL, tamanho BIGINT NOT NULL CHECK(tamanho>0), sha256 TEXT NOT NULL, conteudo {binario} NOT NULL, responsavel TEXT NOT NULL, criado_em TEXT NOT NULL, UNIQUE(vistoria_id,sha256))''',
          'CREATE INDEX IF NOT EXISTS ix_vistorias_moto_data ON vistorias(moto_id,data)',
          'CREATE INDEX IF NOT EXISTS ix_vistorias_placa ON vistorias(placa_registro)',
          'CREATE INDEX IF NOT EXISTS ix_vistoria_anexos ON vistoria_anexos(vistoria_id)',
          f'''CREATE TABLE IF NOT EXISTS trocas_oleo (id {pk}, moto_id {fk} NOT NULL REFERENCES motos(id), placa_registro TEXT NOT NULL, tipo_registro TEXT NOT NULL, data TEXT NOT NULL, km INTEGER NOT NULL CHECK(km>=0), realizado_por TEXT NOT NULL, observacoes TEXT NOT NULL DEFAULT '', usuario TEXT NOT NULL, criado_em TEXT NOT NULL, UNIQUE(moto_id,data,km))''',
          'CREATE INDEX IF NOT EXISTS ix_trocas_oleo_moto_km ON trocas_oleo(moto_id,km DESC,data DESC,id DESC)',
        ]
        with self.con(write=True) as c:
            for sql in schema:
                self.q(c, sql)
            # Migração incremental V1 -> V2: apenas colunas novas, sem apagar
            # registros, usuários, pagamentos ou alterar contratos antigos.
            migrations={
                'motos': {'tipo_veiculo':"TEXT NOT NULL DEFAULT 'MOTO' CHECK(tipo_veiculo IN ('MOTO','CARRO'))"},
                'clientes': {'rg':"TEXT NOT NULL DEFAULT ''",'nacionalidade':"TEXT NOT NULL DEFAULT ''",'estado_civil':"TEXT NOT NULL DEFAULT ''",'profissao':"TEXT NOT NULL DEFAULT ''"},
                'locacoes': {'tipo_contrato':"TEXT NOT NULL DEFAULT 'LEGADO'",'prazo_minimo_fim':"TEXT NOT NULL DEFAULT ''",'valor_residual':'INTEGER NOT NULL DEFAULT 0','contrato_json':"TEXT NOT NULL DEFAULT ''"},
            }
            for tabela, colunas in migrations.items():
                if self.pg:
                    for col, definicao in colunas.items():
                        self.q(c,f'ALTER TABLE {tabela} ADD COLUMN IF NOT EXISTS {col} {definicao}')
                else:
                    existentes={r['name'] for r in self.rows(c,f'PRAGMA table_info({tabela})')}
                    for col, definicao in colunas.items():
                        if col not in existentes:
                            self.q(c,f'ALTER TABLE {tabela} ADD COLUMN {col} {definicao}')

            # Aproveita as leituras anteriores à V4, sem reduzir o hodômetro.
            self.q(c,'''UPDATE motos SET km=(SELECT MAX(v.km) FROM vistorias v WHERE v.moto_id=motos.id)
                        WHERE EXISTS(SELECT 1 FROM vistorias v WHERE v.moto_id=motos.id AND v.km>motos.km)''')

    def possui_usuarios(self):
        return bool(self.first('SELECT id FROM usuarios LIMIT 1'))

    def configurar_admin(self, usuario, senha):
        usuario = caixa(usuario)
        if not usuario or len(senha or '') < 10:
            raise ErroValidacao('CONFIGURE ADMIN_USER E ADMIN_PASSWORD (MÍNIMO 10 CARACTERES).')
        with self.con(write=True) as c:
            if self.pg:
                self.q(c, 'LOCK TABLE usuarios IN SHARE ROW EXCLUSIVE MODE')
            if self.one(c, 'SELECT id FROM usuarios LIMIT 1'):
                return
            id_ = self.insert(c, 'usuarios', dict(usuario=usuario, nome='ADMINISTRAÇÃO', senha=senha_hash(senha), perfil='ADMINISTRADOR', ativo=1))
            self.audit(c, usuario, 'CONFIGURAÇÃO INICIAL', f'USUÁRIO {id_} CRIADO')

    def autenticar(self, usuario, senha):
        with self.con(write=True) as c:
            r = self.one(c, 'SELECT * FROM usuarios WHERE usuario=? AND ativo=1' + (' FOR UPDATE' if self.pg else ''), (caixa(usuario),))
            agora=int(time.time())
            if not r:
                # Trabalho equivalente também para contas inexistentes.
                hashlib.pbkdf2_hmac('sha256', senha.encode(), bytes(16), 600_000)
                return None
            if r['bloqueado_ate']>agora: return None
            if senha_confere(senha, r['senha']):
                self.update(c,'usuarios',r['id'],dict(falhas_login=0,bloqueado_ate=0))
                return dict(id=r['id'], usuario=r['usuario'], perfil=r['perfil'], nome=r['nome'])
            falhas=0 if r['bloqueado_ate'] else r['falhas_login']
            falhas+=1
            self.update(c,'usuarios',r['id'],dict(falhas_login=falhas,bloqueado_ate=agora+300 if falhas>=5 else 0))
            return None

    def usuario_atual(self, id_):
        return self.first('SELECT id,usuario,perfil,nome,ativo FROM usuarios WHERE id=? AND ativo=1', (id_,))

    def salvar_usuario(self, autor, usuario, nome, perfil, senha=None, id_=None, ativo=1):
        usuario, nome = caixa(usuario), caixa(nome)
        if not usuario or not nome or perfil not in ('ADMINISTRADOR','OPERADOR'):
            raise ErroValidacao('PREENCHA USUÁRIO, NOME E PERFIL.')
        if (senha or not id_) and len(senha or '') < 10:
            raise ErroValidacao('A SENHA DEVE TER PELO MENOS 10 CARACTERES.')
        with self.con(write=True) as c:
            if self.pg:
                self.q(c, 'LOCK TABLE usuarios IN SHARE ROW EXCLUSIVE MODE')
            ant = self.lock(c, 'usuarios', id_) if id_ else None
            if ant and ant['ativo'] and ant['perfil']=='ADMINISTRADOR' and (not ativo or perfil!='ADMINISTRADOR'):
                if self.one(c, "SELECT COUNT(*) n FROM usuarios WHERE ativo=1 AND perfil='ADMINISTRADOR'")['n'] <= 1:
                    raise ErroValidacao('MANTENHA PELO MENOS UM ADMINISTRADOR ATIVO.')
            dup = self.one(c,'SELECT id FROM usuarios WHERE usuario=?', (usuario,))
            if dup and dup['id'] != id_:
                raise ErroValidacao('USUÁRIO JÁ CADASTRADO.')
            d = dict(usuario=usuario,nome=nome,perfil=perfil,ativo=int(ativo))
            if senha: d.update(senha=senha_hash(senha),falhas_login=0,bloqueado_ate=0)
            if id_: self.update(c,'usuarios',id_,d)
            else: id_=self.insert(c,'usuarios',d)
            self.audit(c,autor,'SALVAR USUÁRIO', f'{id_} - {usuario} / {perfil}')
            return id_

    def salvar_cliente(self, autor, dados, id_=None):
        d = {k:caixa(dados.get(k)) for k in ('nome','telefone','email','endereco','cnh','observacoes','rg','nacionalidade','estado_civil','profissao')}
        d['cpf'] = digitos(dados.get('cpf'))
        d['validade_cnh'] = str(dados.get('validade_cnh') or '')
        d['ativo'] = int(dados.get('ativo',1))
        if not d['nome'] or len(d['cpf']) not in (11,14) or not d['telefone']:
            raise ErroValidacao('INFORME NOME, CPF/CNPJ (11 OU 14 DÍGITOS) E TELEFONE.')
        with self.con(write=True) as c:
            dup = self.one(c,'SELECT id FROM clientes WHERE cpf=?',(d['cpf'],))
            if dup and dup['id'] != id_:
                raise ErroValidacao('CPF/CNPJ JÁ CADASTRADO.')
            if id_:
                r = self.lock(c,'clientes',id_)
                if not r: raise ErroValidacao('CLIENTE NÃO ENCONTRADO.')
                if not d['ativo'] and self.one(c,"SELECT id FROM locacoes WHERE cliente_id=? AND status='ATIVA'",(id_,)):
                    raise ErroValidacao('CLIENTE POSSUI LOCAÇÃO ATIVA.')
                self.update(c,'clientes',id_,d)
            else: id_=self.insert(c,'clientes',d)
            self.audit(c,autor,'SALVAR CLIENTE',f'CLIENTE Nº {id_}')
            return id_

    def salvar_moto(self, autor, dados, id_=None):
        d = {k:caixa(dados.get(k)) for k in ('marca','modelo','cor','renavam','chassi','observacoes')}
        try: km=km_valido(dados.get('km',0))
        except ValueError as e: raise ErroValidacao(str(e)) from e
        d.update(placa=placa_normalizada(dados.get('placa')),ano=int(dados.get('ano',0)),km=km,ativo=int(dados.get('ativo',1)))
        if not re.fullmatch(r'[A-Z]{3}\d[A-Z0-9]\d{2}',d['placa']) or not d['marca'] or not d['modelo'] or d['ano'] < 1900 or d['km']<0:
            raise ErroValidacao('PREENCHA PLACA VÁLIDA, MARCA, MODELO, ANO E KM.')
        tipo=caixa(dados.get('tipo_veiculo'))
        if tipo and tipo not in TIPOS_VEICULO: raise ErroValidacao('TIPO DE VEÍCULO INVÁLIDO.')
        with self.con(write=True) as c:
            dup = self.one(c,'SELECT id FROM motos WHERE placa=?',(d['placa'],))
            if dup and dup['id'] != id_: raise ErroValidacao('PLACA JÁ CADASTRADA.')
            if id_:
                r=self.lock(c,'motos',id_)
                if not r: raise ErroValidacao('VEÍCULO NÃO ENCONTRADO.')
                d['tipo_veiculo']=tipo or r['tipo_veiculo']
                if d['tipo_veiculo']!=r['tipo_veiculo'] and self.one(c,'SELECT id FROM locacoes WHERE moto_id=?',(id_,)):
                    raise ErroValidacao('NÃO É POSSÍVEL ALTERAR O TIPO DE UM VEÍCULO COM HISTÓRICO DE LOCAÇÕES.')
                if not d['ativo'] and self.one(c,"SELECT id FROM locacoes WHERE moto_id=? AND status='ATIVA'",(id_,)):
                    raise ErroValidacao('ENCERRE A LOCAÇÃO ATIVA ANTES DE INATIVAR.')
                if d['km'] < r['km']: raise ErroValidacao('A QUILOMETRAGEM NÃO PODE DIMINUIR.')
                self.update(c,'motos',id_,d)
            else:
                d['tipo_veiculo']=tipo or 'MOTO'
                id_=self.insert(c,'motos',d)
            self.audit(c,autor,'SALVAR VEÍCULO',f'{id_} - {d["placa"]}')
            return id_

    def frota(self):
        return self.read("""SELECT m.*, CASE WHEN m.ativo=0 THEN 'INATIVA' WHEN EXISTS(SELECT 1 FROM locacoes l WHERE l.moto_id=m.id AND l.status='ATIVA') THEN 'ALUGADA' WHEN EXISTS(SELECT 1 FROM manutencoes t WHERE t.moto_id=m.id AND t.status='ABERTA' AND t.bloqueia=1) THEN 'EM MANUTENÇÃO' ELSE 'DISPONÍVEL' END AS situacao FROM motos m ORDER BY m.placa""")

    def criar_locacao(self, autor, cliente_id, moto_id, inicio, previsao_fim, modalidade, valor, caucao, vencimento, qtd, km, observacoes, contrato=None):
        if modalidade not in ('DIÁRIA','SEMANAL','MENSAL') or valor<=0 or caucao<0 or (contrato is None and not 1<=qtd<=400):
            raise ErroValidacao('VERIFIQUE MODALIDADE, VALOR, CAUÇÃO E QUANTIDADE DE PARCELAS.')
        if inicio>hoje(): raise ErroValidacao('REGISTRE A LOCAÇÃO NA DATA DA RETIRADA OU EM DATA ANTERIOR.')
        if vencimento<inicio or (previsao_fim and previsao_fim<inicio):
            raise ErroValidacao('AS DATAS NÃO PODEM SER ANTERIORES AO INÍCIO.')
        with self.con(write=True) as c:
            moto=self.lock(c,'motos',moto_id)
            cliente=self.lock(c,'clientes',cliente_id)
            if not cliente or not cliente['ativo'] or not moto or not moto['ativo']:
                raise ErroValidacao('CLIENTE OU VEÍCULO INATIVO/INEXISTENTE.')
            if self.one(c,"SELECT id FROM locacoes WHERE moto_id=? AND status='ATIVA'",(moto_id,)) or self.one(c,"SELECT id FROM manutencoes WHERE moto_id=? AND status='ABERTA' AND bloqueia=1",(moto_id,)):
                raise ErroValidacao('VEÍCULO INDISPONÍVEL PARA LOCAÇÃO.')
            if km<moto['km']: raise ErroValidacao('KM DE SAÍDA INFERIOR AO CADASTRO DO VEÍCULO.')
            extras={}
            if contrato is not None:
                if moto['tipo_veiculo']!='MOTO': raise ErroValidacao('O MODELO DE CONTRATO ATUAL É EXCLUSIVO PARA MOTOS. REGISTRE A LOCAÇÃO DO CARRO COM CONTRATO EXTERNO.')
                if modalidade!='SEMANAL': raise ErroValidacao('OS NOVOS CONTRATOS DEVEM SER SEMANAIS.')
                from contratos import preparar_snapshot, PROMESSA
                try:
                    snapshot,vencimentos=preparar_snapshot(contrato,cliente,moto,inicio,vencimento,valor,caucao,km)
                    if dt.date.fromisoformat(snapshot['data_contrato'])>hoje(): raise ValueError('A DATA DO CONTRATO NÃO PODE SER FUTURA.')
                    # Preserva o texto resolvido, dados, valores e prazos do momento da contratação.
                    extras=dict(tipo_contrato=snapshot['tipo'],prazo_minimo_fim=snapshot['fim_minimo'],valor_residual=snapshot['valor_residual'],contrato_json=json.dumps(snapshot,ensure_ascii=False))
                    previsao_fim=dt.date.fromisoformat(snapshot['fim_minimo']) if snapshot['tipo']==PROMESSA else None
                except (ValueError, TypeError) as e:
                    raise ErroValidacao(str(e)) from e
            else:
                if moto['tipo_veiculo']=='CARRO': extras={'tipo_contrato':'CARRO - CONTRATO EXTERNO'}
                if previsao_fim and data_periodo(vencimento,modalidade,qtd-1)>previsao_fim:
                    raise ErroValidacao('HÁ VENCIMENTOS APÓS A PREVISÃO DE DEVOLUÇÃO. AJUSTE A QUANTIDADE OU A DATA.')
                vencimentos=[data_periodo(vencimento,modalidade,n) for n in range(qtd)]
            id_=self.insert(c,'locacoes',dict(cliente_id=cliente_id,moto_id=moto_id,inicio=str(inicio),previsao_fim=str(previsao_fim or ''),modalidade=modalidade,valor=valor,caucao=caucao,vencimento_inicial=str(vencimento),km_saida=km,observacoes=caixa(observacoes),status='ATIVA',**extras))
            for n,data_parcela in enumerate(vencimentos):
                self.insert(c,'parcelas',dict(locacao_id=id_,numero=n+1,vencimento=str(data_parcela),valor=valor))
            self.update(c,'motos',moto_id,dict(km=km))
            self.audit(c,autor,'NOVA LOCAÇÃO',f'LOCAÇÃO Nº {id_} - {moto["placa"]}')
            return id_

    def locacoes(self):
        return self.read('''SELECT l.*, c.nome AS cliente,c.cpf,c.telefone,m.placa,m.marca,m.modelo FROM locacoes l JOIN clientes c ON c.id=l.cliente_id JOIN motos m ON m.id=l.moto_id ORDER BY l.id DESC''')

    def estender(self, autor, id_, quantidade):
        if not 1<=quantidade<=400: raise ErroValidacao('QUANTIDADE INVÁLIDA.')
        with self.con(write=True) as c:
            l=self.lock(c,'locacoes',id_)
            if not l or l['status']!='ATIVA': raise ErroValidacao('LOCAÇÃO NÃO ESTÁ ATIVA.')
            n=self.one(c,'SELECT COALESCE(MAX(numero),0) n FROM parcelas WHERE locacao_id=?',(id_,))['n']
            base=dt.date.fromisoformat(l['vencimento_inicial'])
            for i in range(n,n+quantidade):
                self.insert(c,'parcelas',dict(locacao_id=id_, numero=i+1, vencimento=str(data_periodo(base,l['modalidade'],i)),valor=l['valor']))
            final=str(data_periodo(base,l['modalidade'],n+quantidade-1))
            if l['previsao_fim'] and final>l['previsao_fim']:
                self.update(c,'locacoes',id_,dict(previsao_fim=final))
            self.audit(c,autor,'PRORROGAR LOCAÇÃO',f'LOCAÇÃO Nº {id_}: +{quantidade} PARCELAS')

    def encerrar(self,autor,id_,fim,km,cancelar_futuras,confirmar_antecipada=False):
        with self.con(write=True) as c:
            l=self.lock(c,'locacoes',id_)
            if not l or l['status']!='ATIVA': raise ErroValidacao('LOCAÇÃO NÃO ESTÁ ATIVA.')
            if str(fim)<l['inicio'] or fim>hoje(): raise ErroValidacao('DATA DE DEVOLUÇÃO INVÁLIDA.')
            if l.get('prazo_minimo_fim') and str(fim)<l['prazo_minimo_fim'] and not confirmar_antecipada:
                raise ErroValidacao('DEVOLUÇÃO ANTES DO PRAZO MÍNIMO. CONFIRME A DEVOLUÇÃO ANTECIPADA PARA PROSSEGUIR.')
            m=self.lock(c,'motos',l['moto_id'])
            if km<max(m['km'],l['km_saida']): raise ErroValidacao('KM DE DEVOLUÇÃO NÃO PODE SER MENOR QUE O KM ATUAL.')
            if cancelar_futuras:
                self.q(c,"""UPDATE parcelas SET cancelada=1 WHERE locacao_id=? AND vencimento>? AND NOT EXISTS(SELECT 1 FROM pagamentos p WHERE p.parcela_id=parcelas.id AND p.estornado=0)""",(id_,str(fim)))
            self.update(c,'locacoes',id_,dict(status='ENCERRADA',fim=str(fim),km_retorno=km))
            self.update(c,'motos',m['id'],dict(km=km))
            self.audit(c,autor,'ENCERRAR LOCAÇÃO',f'LOCAÇÃO Nº {id_} - DEVOLUÇÃO {br(fim)}')

    def cancelar_locacao(self,autor,id_):
        with self.con(write=True) as c:
            l=self.lock(c,'locacoes',id_)
            if not l or l['status']!='ATIVA': raise ErroValidacao('APENAS LOCAÇÃO ATIVA PODE SER CANCELADA.')
            self.lock(c,'motos',l['moto_id'])
            if self.one(c,'SELECT pg.id FROM pagamentos pg JOIN parcelas p ON p.id=pg.parcela_id WHERE p.locacao_id=? AND pg.estornado=0 LIMIT 1',(id_,)):
                raise ErroValidacao('EXISTEM PAGAMENTOS ATIVOS. ESTORNE-OS ANTES DO CANCELAMENTO.')
            self.q(c,'UPDATE parcelas SET cancelada=1 WHERE locacao_id=?',(id_,))
            self.update(c,'locacoes',id_,dict(status='CANCELADA',fim=str(hoje())))
            self.audit(c,autor,'CANCELAR LOCAÇÃO',f'LOCAÇÃO Nº {id_}')

    def parcelas(self):
        data=str(hoje())
        rs=self.read('''SELECT p.*, l.status AS locacao_status,c.nome AS cliente,c.cpf,m.placa,COALESCE((SELECT SUM(g.valor) FROM pagamentos g WHERE g.parcela_id=p.id AND g.estornado=0),0) AS recebido FROM parcelas p JOIN locacoes l ON l.id=p.locacao_id JOIN clientes c ON c.id=l.cliente_id JOIN motos m ON m.id=l.moto_id ORDER BY p.vencimento,p.id''')
        for p in rs:
            p['saldo']=0 if p['cancelada'] else max(0,p['valor']-p['recebido'])
            p['situacao']='CANCELADA' if p['cancelada'] else ('PAGA' if p['saldo']==0 else ('VENCIDA' if p['vencimento']<data else ('PARCIAL' if p['recebido'] else 'A VENCER')))
        return rs

    def receber(self,autor,parcela_id,data,valor,forma,observacoes):
        if valor<=0 or data>hoje(): raise ErroValidacao('INFORME VALOR POSITIVO E DATA NÃO FUTURA.')
        with self.con(write=True) as c:
            ref=self.one(c,'SELECT locacao_id FROM parcelas WHERE id=?',(parcela_id,))
            if not ref: raise ErroValidacao('PARCELA NÃO ENCONTRADA.')
            l=self.lock(c,'locacoes',ref['locacao_id'])
            p=self.lock(c,'parcelas',parcela_id)
            if p['cancelada'] or l['status']=='CANCELADA': raise ErroValidacao('PARCELA CANCELADA.')
            total=self.one(c,'SELECT COALESCE(SUM(valor),0) n FROM pagamentos WHERE parcela_id=? AND estornado=0',(parcela_id,))['n']
            if valor>p['valor']-total: raise ErroValidacao('PAGAMENTO SUPERIOR AO SALDO DA PARCELA.')
            id_=self.insert(c,'pagamentos',dict(parcela_id=parcela_id,data=str(data),valor=valor,forma=caixa(forma),observacoes=caixa(observacoes),usuario=autor))
            self.audit(c,autor,'BAIXAR PARCELA',f'PAGAMENTO Nº {id_} - PARCELA Nº {parcela_id}')
            return id_

    def pagamentos(self):
        return self.read('''SELECT g.*,p.numero,p.locacao_id,c.nome AS cliente,c.cpf,m.placa FROM pagamentos g JOIN parcelas p ON p.id=g.parcela_id JOIN locacoes l ON l.id=p.locacao_id JOIN clientes c ON c.id=l.cliente_id JOIN motos m ON m.id=l.moto_id ORDER BY g.data DESC,g.id DESC''')

    def estornar(self,autor,id_):
        with self.con(write=True) as c:
            g=self.one(c,'SELECT * FROM pagamentos WHERE id=?',(id_,))
            if not g: raise ErroValidacao('PAGAMENTO NÃO ENCONTRADO.')
            p=self.one(c,'SELECT * FROM parcelas WHERE id=?',(g['parcela_id'],))
            self.lock(c,'locacoes',p['locacao_id'])
            self.lock(c,'parcelas',p['id'])
            g=self.lock(c,'pagamentos',id_)
            if g['estornado']: raise ErroValidacao('PAGAMENTO JÁ ESTORNADO.')
            self.update(c,'pagamentos',id_,dict(estornado=1))
            self.audit(c,autor,'ESTORNAR PAGAMENTO',f'PAGAMENTO Nº {id_}')

    def abrir_manutencao(self,autor,moto_id,data,km,descricao,fornecedor,custo,bloqueia):
        if not caixa(descricao) or custo<0 or data>hoje(): raise ErroValidacao('PREENCHA DESCRIÇÃO E CUSTO VÁLIDO.')
        with self.con(write=True) as c:
            m=self.lock(c,'motos',moto_id)
            if not m or km<m['km']: raise ErroValidacao('VEÍCULO OU KM INVÁLIDO.')
            if bloqueia and self.one(c,"SELECT id FROM locacoes WHERE moto_id=? AND status='ATIVA'",(moto_id,)):
                raise ErroValidacao('VEÍCULO ALUGADO. ENCERRE A LOCAÇÃO OU REGISTRE MANUTENÇÃO SEM BLOQUEIO.')
            id_=self.insert(c,'manutencoes',dict(moto_id=moto_id,abertura=str(data),km=km,descricao=caixa(descricao),fornecedor=caixa(fornecedor),custo=custo,status='ABERTA',bloqueia=int(bloqueia)))
            self.update(c,'motos',moto_id,dict(km=km))
            self.audit(c,autor,'ABRIR MANUTENÇÃO',f'ORDEM Nº {id_}')
            return id_

    def fechar_manutencao(self,autor,id_,data,custo):
        with self.con(write=True) as c:
            o=self.lock(c,'manutencoes',id_)
            if not o or o['status']!='ABERTA' or str(data)<o['abertura'] or custo<0 or data>hoje(): raise ErroValidacao('VERIFIQUE ORDEM, DATA E CUSTO.')
            self.lock(c,'motos',o['moto_id'])
            self.update(c,'manutencoes',id_,dict(fechamento=str(data),custo=custo,status='CONCLUÍDA'))
            self.audit(c,autor,'CONCLUIR MANUTENÇÃO',f'ORDEM Nº {id_}')

    def manutencoes(self):
        return self.read('SELECT t.*,m.placa,m.modelo FROM manutencoes t JOIN motos m ON m.id=t.moto_id ORDER BY t.id DESC')

    def criar_multa(self,autor,moto_id,locacao_id,data,vencimento,protocolo,descricao,valor,observacoes):
        if valor<=0 or not caixa(descricao) or data>hoje() or (vencimento and vencimento<data): raise ErroValidacao('VERIFIQUE DESCRIÇÃO, VALOR E VENCIMENTO.')
        with self.con(write=True) as c:
            if not self.one(c,'SELECT id FROM motos WHERE id=?',(moto_id,)): raise ErroValidacao('VEÍCULO INVÁLIDO.')
            if locacao_id:
                l=self.one(c,'SELECT * FROM locacoes WHERE id=? AND moto_id=?',(locacao_id,moto_id))
                if not l or l['status']=='CANCELADA' or str(data)<l['inicio'] or (l['fim'] and str(data)>l['fim']): raise ErroValidacao('LOCAÇÃO NÃO CORRESPONDE AO VEÍCULO OU À DATA DA INFRAÇÃO.')
            id_=self.insert(c,'multas',dict(moto_id=moto_id,locacao_id=locacao_id,data_infracao=str(data),vencimento=str(vencimento or ''),protocolo=caixa(protocolo),descricao=caixa(descricao),valor=valor,observacoes=caixa(observacoes)))
            self.audit(c,autor,'CADASTRAR MULTA',f'MULTA Nº {id_}')
            return id_

    def atualizar_multa(self,autor,id_,pago,data_paga,reembolso,data_reembolso):
        with self.con(write=True) as c:
            m=self.lock(c,'multas',id_)
            if not m or min(pago,reembolso)<0 or (pago and not data_paga) or (reembolso and not data_reembolso): raise ErroValidacao('INFORME OS VALORES E AS DATAS CORRESPONDENTES.')
            if (data_paga and data_paga>hoje()) or (data_reembolso and data_reembolso>hoje()): raise ErroValidacao('DATAS DE PAGAMENTO NÃO PODEM SER FUTURAS.')
            self.update(c,'multas',id_,dict(valor_pago=pago,data_pagamento=str(data_paga or '') if pago else '',reembolso=reembolso,data_reembolso=str(data_reembolso or '') if reembolso else ''))
            self.audit(c,autor,'ATUALIZAR MULTA',f'MULTA Nº {id_}')

    def multas(self):
        return self.read('''SELECT x.*,m.placa,c.nome AS cliente FROM multas x JOIN motos m ON m.id=x.moto_id LEFT JOIN locacoes l ON l.id=x.locacao_id LEFT JOIN clientes c ON c.id=l.cliente_id ORDER BY x.id DESC''')

    # V3: vistorias e anexos. As mídias são gravadas na mesma transação, em
    # BYTEA (PostgreSQL) / BLOB (SQLite). Nenhuma pasta local é usada no deploy.
    def contratos_para_vistoria(self, moto_id):
        return self.read('''SELECT l.id,l.status,l.inicio,l.fim,c.nome AS cliente FROM locacoes l JOIN clientes c ON c.id=l.cliente_id WHERE l.moto_id=? AND l.status<>'CANCELADA' ORDER BY CASE WHEN l.status='ATIVA' THEN 0 ELSE 1 END,l.id DESC''',(moto_id,))

    def _gravar_anexos_vistoria(self,c,autor,vistoria_id,anexos):
        criado_em=dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')
        for item in anexos:
            self.insert(c,'vistoria_anexos',dict(vistoria_id=vistoria_id,responsavel=autor,criado_em=criado_em,**item))

    def criar_vistoria(self,autor,placa,locacao_id,tipo,data,hora,km,combustivel,checklist,avarias,observacoes,anexos=None):
        from vistorias import validar_inspecao,validar_anexos
        try:
            arquivos=validar_anexos(anexos)
        except (ValueError,TypeError) as e: raise ErroValidacao(str(e)) from e
        placa=placa_normalizada(placa)
        with self.con(write=True) as c:
            ref=self.one(c,'SELECT id FROM motos WHERE placa=?',(placa,))
            if not ref: raise ErroValidacao('PLACA NÃO ENCONTRADA. CADASTRE O VEÍCULO PRIMEIRO.')
            m=self.lock(c,'motos',ref['id'])
            if not m or m['placa']!=placa: raise ErroValidacao('A PLACA FOI ATUALIZADA. PESQUISE NOVAMENTE.')
            try:
                dados=validar_inspecao(tipo,data,hora,km,combustivel,checklist,avarias,observacoes,m['tipo_veiculo'])
            except (ValueError,TypeError) as e: raise ErroValidacao(str(e)) from e
            dados['checklist']=json.dumps(dados['checklist'],ensure_ascii=False)
            locatario=''
            if locacao_id is not None:
                l=self.one(c,'''SELECT l.moto_id,l.status,l.inicio,l.fim,c.nome AS cliente FROM locacoes l JOIN clientes c ON c.id=l.cliente_id WHERE l.id=?''',(locacao_id,))
                if not l or l['moto_id']!=m['id'] or l['status']=='CANCELADA': raise ErroValidacao('CONTRATO NÃO CORRESPONDE AO VEÍCULO.')
                if str(data)<l['inicio'] or (l['status']=='ENCERRADA' and l['fim'] and str(data)>l['fim']):
                    raise ErroValidacao('DATA DA VISTORIA FORA DO PERÍODO DO CONTRATO. SELECIONE O CONTRATO CORRETO OU NÃO VINCULE.')
                locatario=l['cliente']
            id_=self.insert(c,'vistorias',dict(moto_id=m['id'],locacao_id=locacao_id,placa_registro=m['placa'],moto_registro=f"{m['marca']} {m['modelo']}",locatario_registro=locatario,responsavel=autor,criado_em=dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'),**dados))
            self._gravar_anexos_vistoria(c,autor,id_,arquivos)
            if dados['km']>m['km']:
                self.update(c,'motos',m['id'],dict(km=dados['km']))
                self.audit(c,autor,'ATUALIZAR KM POR VISTORIA',f"{placa}: {m['km']} -> {dados['km']} KM, VISTORIA Nº {id_}")
            self.audit(c,autor,'REGISTRAR VISTORIA',f'VISTORIA Nº {id_} - {placa} - {tipo} - {len(arquivos)} ANEXO(S)')
            return id_

    def vistorias(self,placa=None,tipo=None,inicio=None,fim=None):
        filtros=[]; args=[]
        if placa:
            p=placa_normalizada(placa); filtros.append('(m.placa=? OR v.placa_registro=?)'); args.extend((p,p))
        if tipo: filtros.append('v.tipo=?'); args.append(tipo)
        if inicio: filtros.append('v.data>=?'); args.append(str(inicio))
        if fim: filtros.append('v.data<=?'); args.append(str(fim))
        cond=' WHERE '+' AND '.join(filtros) if filtros else ''
        return self.read('''SELECT v.*,m.placa AS placa_atual,COALESCE((SELECT COUNT(*) FROM vistoria_anexos a WHERE a.vistoria_id=v.id),0) AS quantidade_anexos,COALESCE((SELECT SUM(a.tamanho) FROM vistoria_anexos a WHERE a.vistoria_id=v.id),0) AS tamanho_anexos FROM vistorias v JOIN motos m ON m.id=v.moto_id'''+cond+' ORDER BY v.data DESC,v.hora DESC,v.id DESC',tuple(args))

    def anexos_vistoria(self,vistoria_id):
        # Nunca inclui os binários na consulta da listagem.
        return self.read('''SELECT id,vistoria_id,nome,tipo,mime,tamanho,sha256,responsavel,criado_em FROM vistoria_anexos WHERE vistoria_id=? ORDER BY id''',(vistoria_id,))

    def obter_anexo_vistoria(self,vistoria_id,anexo_id):
        r=self.first('SELECT * FROM vistoria_anexos WHERE id=? AND vistoria_id=?',(anexo_id,vistoria_id))
        if not r: raise ErroValidacao('ANEXO NÃO ENCONTRADO NESTA VISTORIA.')
        b=bytes(r['conteudo'])
        if len(b)!=r['tamanho'] or hashlib.sha256(b).hexdigest()!=r['sha256']: raise ErroValidacao('O ARQUIVO NÃO PASSOU NA VERIFICAÇÃO DE INTEGRIDADE.')
        r['conteudo']=b
        return r

    def adicionar_anexos_vistoria(self,autor,vistoria_id,anexos):
        from vistorias import validar_anexos
        with self.con(write=True) as c:
            v=self.lock(c,'vistorias',vistoria_id)
            if not v: raise ErroValidacao('VISTORIA NÃO ENCONTRADA.')
            existentes=self.rows(c,'SELECT sha256,tamanho FROM vistoria_anexos WHERE vistoria_id=?',(vistoria_id,))
            try: arquivos=validar_anexos(anexos,existentes)
            except (ValueError,TypeError) as e: raise ErroValidacao(str(e)) from e
            if not arquivos: raise ErroValidacao('SELECIONE AO MENOS UM ARQUIVO PARA ANEXAR.')
            self._gravar_anexos_vistoria(c,autor,vistoria_id,arquivos)
            self.audit(c,autor,'ADICIONAR ANEXOS DE VISTORIA',f'VISTORIA Nº {vistoria_id}: +{len(arquivos)} ANEXO(S)')
            return len(arquivos)

    def armazenamento_vistorias(self):
        return self.first('SELECT COUNT(*) AS quantidade,COALESCE(SUM(tamanho),0) AS tamanho FROM vistoria_anexos')

    # V4: histórico de trocas e alerta por distância percorrida.
    def _veiculo_por_placa(self,c,placa):
        placa=placa_normalizada(placa)
        ref=self.one(c,'SELECT id FROM motos WHERE placa=?',(placa,))
        if not ref: raise ErroValidacao('PLACA NÃO ENCONTRADA NA FROTA.')
        m=self.lock(c,'motos',ref['id'])
        if not m or m['placa']!=placa: raise ErroValidacao('A PLACA FOI ALTERADA. PESQUISE NOVAMENTE.')
        return m

    def atualizar_km(self,autor,placa,km,observacoes=''):
        try: km=km_valido(km)
        except ValueError as e: raise ErroValidacao(str(e)) from e
        obs=caixa(observacoes)
        if len(obs)>1000: raise ErroValidacao('LIMITE DE 1.000 CARACTERES NAS OBSERVAÇÕES.')
        with self.con(write=True) as c:
            m=self._veiculo_por_placa(c,placa)
            if km<m['km']: raise ErroValidacao('O KM INFORMADO NÃO PODE SER INFERIOR AO KM ATUAL.')
            if km==m['km']: raise ErroValidacao('O KM INFORMADO É IGUAL AO KM ATUAL.')
            self.update(c,'motos',m['id'],dict(km=km))
            self.audit(c,autor,'ATUALIZAR KM MANUAL',f"{m['placa']}: {m['km']} -> {km} KM. {obs}")

    def registrar_troca_oleo(self,autor,placa,data,km,realizado_por,observacoes=''):
        try: km=km_valido(km)
        except ValueError as e: raise ErroValidacao(str(e)) from e
        if not isinstance(data,dt.date) or isinstance(data,dt.datetime) or data>hoje():
            raise ErroValidacao('INFORME UMA DATA DE TROCA VÁLIDA, NÃO FUTURA.')
        realizado_por=caixa(realizado_por); obs=caixa(observacoes)
        if realizado_por not in RESPONSAVEIS or len(obs)>1000:
            raise ErroValidacao('CONFIRA O RESPONSÁVEL E O LIMITE DE 1.000 CARACTERES NAS OBSERVAÇÕES.')
        with self.con(write=True) as c:
            m=self._veiculo_por_placa(c,placa)
            if self.one(c,'SELECT id FROM trocas_oleo WHERE moto_id=? AND data=? AND km=?',(m['id'],str(data),km)):
                raise ErroValidacao('ESTA TROCA DE ÓLEO JÁ FOI REGISTRADA.')
            # Não aceita histórico contraditório (data antiga com KM superior a uma troca posterior, ou vice-versa).
            if self.one(c,'SELECT id FROM trocas_oleo WHERE moto_id=? AND ((data<? AND km>?) OR (data>? AND km<?))',(m['id'],str(data),km,str(data),km)):
                raise ErroValidacao('A DATA E O KM NÃO SÃO COMPATÍVEIS COM O HISTÓRICO DE TROCAS.')
            id_=self.insert(c,'trocas_oleo',dict(moto_id=m['id'],placa_registro=m['placa'],tipo_registro=m['tipo_veiculo'],data=str(data),km=km,realizado_por=realizado_por,observacoes=obs,usuario=autor,criado_em=dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')))
            if km>m['km']:
                self.update(c,'motos',m['id'],dict(km=km))
            self.audit(c,autor,'REGISTRAR TROCA DE ÓLEO',f"TROCA Nº {id_} - {m['placa']} - {km} KM - {br(data)}")
            return id_

    def controle_oleo(self, incluir_inativos=False):
        rows=self.read("""SELECT m.id,m.placa,m.tipo_veiculo,m.marca,m.modelo,m.km,m.ativo,
                    t.km AS ultima_km,t.data AS ultima_data,t.realizado_por AS ultimo_responsavel,
                    c.nome AS cliente
                    FROM motos m LEFT JOIN trocas_oleo t ON t.id=(SELECT id FROM trocas_oleo
                    WHERE moto_id=m.id ORDER BY km DESC,data DESC,id DESC LIMIT 1)
                    LEFT JOIN locacoes l ON l.moto_id=m.id AND l.status='ATIVA'
                    LEFT JOIN clientes c ON c.id=l.cliente_id
                    WHERE (?=1 OR m.ativo=1)""",(int(incluir_inativos),))
        for r in rows:
            r.update(situacao_oleo(r['tipo_veiculo'],r['km'],r['ultima_km']))
        return sorted(rows,key=lambda r:(STATUS_OLEO.index(r['status_oleo']),r['restante'] if r['restante'] is not None else 0,r['placa']))

    def historico_trocas(self,placa=None):
        cond=''; args=()
        if placa:
            p=placa_normalizada(placa); cond=' WHERE (m.placa=? OR t.placa_registro=?)'; args=(p,p)
        return self.read("""SELECT t.*,m.placa AS placa_atual,m.marca,m.modelo
                    FROM trocas_oleo t JOIN motos m ON m.id=t.moto_id"""+cond+' ORDER BY t.data DESC,t.km DESC,t.id DESC',args)
