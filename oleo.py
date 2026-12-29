"""Controle por quilometragem desde a última troca de óleo registrada."""
TIPOS_VEICULO = ('MOTO', 'CARRO')
REGRAS_OLEO = {'MOTO': (1000, 100), 'CARRO': (10000, 1000)}
STATUS_OLEO = ('VENCIDO', 'PRÓXIMO DA TROCA', 'SEM REGISTRO', 'EM DIA')
RESPONSAVEIS = ('CLIENTE', 'LOCADORA', 'OFICINA', 'OUTRO')
MAX_KM = 9_999_999


def km_valido(valor):
    try:
        km = int(valor)
        if km != float(valor) or not 0 <= km <= MAX_KM:
            raise ValueError
        return km
    except (ValueError, TypeError, OverflowError):
        raise ValueError('INFORME UMA QUILOMETRAGEM INTEIRA VÁLIDA.')


def situacao_oleo(tipo, km_atual, ultima_km):
    intervalo, aviso = REGRAS_OLEO[tipo]
    if ultima_km is None:
        return dict(intervalo=intervalo, antecedencia=aviso, proxima_km=None,
                    restante=None, percorridos=None, status_oleo='SEM REGISTRO')
    proxima = ultima_km + intervalo
    restante = proxima - km_atual
    status = ('VENCIDO' if restante <= 0 else
              'PRÓXIMO DA TROCA' if restante <= aviso else 'EM DIA')
    return dict(intervalo=intervalo, antecedencia=aviso, proxima_km=proxima,
                restante=restante, percorridos=km_atual-ultima_km, status_oleo=status)
