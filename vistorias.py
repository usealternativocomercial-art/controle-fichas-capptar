"""Regras de vistoria, validação de anexos e formatação (V3)."""
from __future__ import annotations
from pathlib import PurePosixPath
from io import BytesIO
from hashlib import sha256
from datetime import datetime, date, time, timedelta
from zoneinfo import ZoneInfo
import re

TIPOS_VISTORIA=('RETIRADA','SEMANAL','MENSAL','DEVOLUÇÃO')
CHECKLIST=(
    'PNEUS DIANTEIRO E TRASEIRO','RODAS E AROS','FREIOS','SUSPENSÃO',
    'FAROL, LANTERNA E SETAS','RETROVISORES','PAINEL E HODÔMETRO','BUZINA',
    'MOTOR E FUNCIONAMENTO','NÍVEL DE ÓLEO E VAZAMENTOS','CORRENTE / TRANSMISSÃO',
    'CARENAGENS E PINTURA','TANQUE E BANCO','CHAVE E DOCUMENTAÇÃO',
)
CHECKLIST_CARRO=(
    'PNEUS E ESTEPE','RODAS E AROS','FREIOS','SUSPENSÃO',
    'FARÓIS, LANTERNAS E SETAS','RETROVISORES','PAINEL E HODÔMETRO','BUZINA',
    'MOTOR E FUNCIONAMENTO','NÍVEL DE ÓLEO E VAZAMENTOS','CÂMBIO E TRANSMISSÃO',
    'CARROCERIA E PINTURA','VIDROS E LIMPADORES','BANCOS E INTERIOR',
    'CINTOS DE SEGURANÇA','AR-CONDICIONADO','CHAVE E DOCUMENTAÇÃO','ACESSÓRIOS E FERRAMENTAS',
)
def checklist_veiculo(tipo): return CHECKLIST_CARRO if tipo=='CARRO' else CHECKLIST
CONDICOES=('NÃO VERIFICADO','OK','COM AVARIA','NÃO SE APLICA')
COMBUSTIVEL=('NÃO INFORMADO','RESERVA / VAZIO','1/4','1/2','3/4','CHEIO')
FOTO_EXT=('jpg','jpeg','png','webp','heic','heif')
VIDEO_EXT=('mp4','mov','webm','m4v')
MB=1024*1024
MAX_FOTO=10*MB
MAX_VIDEO=40*MB
MAX_TOTAL=80*MB
MAX_ARQUIVOS=16
TZ=ZoneInfo('America/Sao_Paulo')


def agora_local(): return datetime.now(TZ)
def caixa(v): return str(v or '').strip().upper()
def tamanho_mb(n): return f'{int(n or 0)/MB:.2f}'.replace('.',',')+' MB'

def validar_inspecao(tipo,data,hora,km,combustivel,checklist,avarias,observacoes,tipo_veiculo="MOTO"):
    if tipo not in TIPOS_VISTORIA: raise ValueError('SELECIONE UM TIPO DE VISTORIA VÁLIDO.')
    if not isinstance(data,date) or not isinstance(hora,time): raise ValueError('DATA OU HORA DE VISTORIA INVÁLIDA.')
    momento=datetime.combine(data,hora).replace(tzinfo=TZ)
    if momento>agora_local()+timedelta(minutes=2): raise ValueError('A DATA E A HORA DA VISTORIA NÃO PODEM SER FUTURAS.')
    try: km=int(km)
    except (ValueError,TypeError): raise ValueError('INFORME A QUILOMETRAGEM.')
    if not 0<=km<=9_999_999: raise ValueError('QUILOMETRAGEM INVÁLIDA.')
    if combustivel not in COMBUSTIVEL: raise ValueError('NÍVEL DE COMBUSTÍVEL INVÁLIDO.')
    if set(checklist)!=set(checklist_veiculo(tipo_veiculo)): raise ValueError('CONFIRA OS ITENS DO CHECKLIST.')
    if any(x not in CONDICOES for x in checklist.values()): raise ValueError('CONDIÇÃO DE ITEM INVÁLIDA.')
    avarias,observacoes=caixa(avarias),caixa(observacoes)
    if len(avarias)>2500 or len(observacoes)>2500: raise ValueError('LIMITE DE 2.500 CARACTERES EM CADA CAMPO DE TEXTO.')
    if 'COM AVARIA' in checklist.values() and not avarias: raise ValueError('DESCREVA AS AVARIAS IDENTIFICADAS NO CHECKLIST.')
    if avarias or 'COM AVARIA' in checklist.values(): resultado='COM AVARIAS'
    elif 'NÃO VERIFICADO' in checklist.values() or not any(x=='OK' for x in checklist.values()): resultado='PENDENTE DE VERIFICAÇÃO'
    else: resultado='CONFORME'
    return dict(tipo=tipo,data=data.isoformat(),hora=hora.strftime('%H:%M'),km=km,combustivel=combustivel,checklist=dict(checklist),avarias=avarias,observacoes=observacoes,resultado=resultado)


def nome_seguro(nome):
    nome=PurePosixPath(str(nome or '').replace('\\','/')).name
    nome=re.sub(r'[\x00-\x1f\x7f]','',nome).strip()
    if not nome or len(nome)>180: raise ValueError('NOME DE ARQUIVO INVÁLIDO OU MUITO LONGO (MÁX. 180 CARACTERES).')
    return nome


def _validar_foto(ext, dados, nome):
    if ext in ('heic','heif'):
        if len(dados)<16 or dados[4:8]!=b'ftyp' or not any(b in dados[8:80] for b in (b'heic',b'heix',b'hevc',b'hevx',b'mif1',b'msf1')):
            raise ValueError(f'FOTO HEIC/HEIF INVÁLIDA: {nome}.')
        return 'image/heic' if ext=='heic' else 'image/heif'
    from PIL import Image
    try:
        with Image.open(BytesIO(dados)) as im:
            formato=im.format
            if im.width*im.height>50_000_000: raise ValueError('RESOLUÇÃO ACIMA DO LIMITE (50 MEGAPIXELS).')
            if formato!= {'jpg':'JPEG','jpeg':'JPEG','png':'PNG','webp':'WEBP'}.get(ext): raise ValueError('FORMATO INCOMPATÍVEL COM A EXTENSÃO.')
            im.verify()
    except Exception as exc:
        raise ValueError(f'FOTO INVÁLIDA OU INCOMPATÍVEL: {nome}.') from exc
    return {'jpg':'image/jpeg','jpeg':'image/jpeg','png':'image/png','webp':'image/webp'}[ext]


def _validar_video(ext,dados,nome):
    if ext=='webm':
        if len(dados)<12 or not dados.startswith(b'\x1a\x45\xdf\xa3'): raise ValueError(f'VÍDEO WEBM INVÁLIDO: {nome}.')
        return 'video/webm'
    # MP4, M4V e MOV compartilham contêiner ISO BMFF/QuickTime. Verifica a assinatura
    # do contêiner; a possibilidade de reprodução ainda depende do codec do celular.
    blocos=(b'ftyp',b'moov',b'mdat',b'wide',b'free')
    if len(dados)<12 or dados[4:8] not in blocos: raise ValueError(f'VÍDEO MP4/MOV/M4V INVÁLIDO: {nome}.')
    return 'video/quicktime' if ext=='mov' else 'video/mp4'


def validar_anexos(anexos,existentes=()):
    existentes=list(existentes); hashes={x['sha256'] for x in existentes}; total=sum(int(x['tamanho']) for x in existentes)
    anexos=list(anexos or [])
    if len(existentes)+len(anexos)>MAX_ARQUIVOS: raise ValueError(f'MÁXIMO DE {MAX_ARQUIVOS} ANEXOS POR VISTORIA.')
    saida=[]
    for arq in anexos:
        nome=nome_seguro(arq.get('nome')); tipo=arq.get('tipo'); dados=arq.get('conteudo'); ext=nome.rsplit('.',1)[-1].lower() if '.' in nome else ''
        if not isinstance(dados,(bytes,bytearray,memoryview)) or not len(dados): raise ValueError(f'ARQUIVO VAZIO OU INVÁLIDO: {nome}.')
        dados=bytes(dados); tamanho=len(dados)
        if tipo=='FOTO':
            if ext not in FOTO_EXT: raise ValueError(f'FORMATO DE FOTO NÃO ACEITO: {nome}.')
            if tamanho>MAX_FOTO: raise ValueError(f'FOTO ACIMA DE {MAX_FOTO//MB} MB: {nome}.')
            mime=_validar_foto(ext,dados,nome)
        elif tipo=='VÍDEO':
            if ext not in VIDEO_EXT: raise ValueError(f'FORMATO DE VÍDEO NÃO ACEITO: {nome}.')
            if tamanho>MAX_VIDEO: raise ValueError(f'VÍDEO ACIMA DE {MAX_VIDEO//MB} MB: {nome}.')
            mime=_validar_video(ext,dados,nome)
        else: raise ValueError('TIPO DE ANEXO INVÁLIDO.')
        total+=tamanho
        if total>MAX_TOTAL: raise ValueError(f'LIMITE DE {MAX_TOTAL//MB} MB SOMANDO TODOS OS ANEXOS DA VISTORIA.')
        digest=sha256(dados).hexdigest()
        if digest in hashes: raise ValueError(f'ARQUIVO JÁ ANEXADO NESTA VISTORIA: {nome}.')
        hashes.add(digest); saida.append(dict(nome=nome,tipo=tipo,mime=mime,tamanho=tamanho,sha256=digest,conteudo=dados))
    return saida


def uploads_para_anexos(fotos,videos):
    pares=[('FOTO',x) for x in (fotos or [])]+[('VÍDEO',x) for x in (videos or [])]
    if len(pares)>MAX_ARQUIVOS: raise ValueError(f'MÁXIMO DE {MAX_ARQUIVOS} ANEXOS POR VISTORIA.')
    total=0; resultado=[]
    for tipo,x in pares:
        size=int(x.size); total+=size; maximo=MAX_FOTO if tipo=='FOTO' else MAX_VIDEO
        if size>maximo: raise ValueError(f'{tipo} ACIMA DE {maximo//MB} MB: {x.name}.')
        if total>MAX_TOTAL: raise ValueError(f'LIMITE DE {MAX_TOTAL//MB} MB POR VISTORIA.')
        resultado.append(dict(nome=x.name,tipo=tipo,conteudo=x.getvalue()))
    return resultado
