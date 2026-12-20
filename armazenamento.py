import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from contextlib import contextmanager
import psycopg
from psycopg.conninfo import conninfo_to_dict
from cryptography.fernet import Fernet


def gerar_hash_senha(senha):
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", senha.encode(), bytes.fromhex(salt), 600000)
    return salt + ":" + digest.hex()


def conferir_senha(senha, hash_salvo):
    salt, digest = hash_salvo.split(":")
    calc = hashlib.pbkdf2_hmac("sha256", senha.encode(), bytes.fromhex(salt), 600000)
    return hmac.compare_digest(calc.hex(), digest)


class Banco:
    def __init__(self, url, chave, dias):
        self.url = url
        self.fernet = Fernet(chave.encode())
        self.dias = int(dias)
        if not 1 <= self.dias <= 3650:
            raise ValueError("Configure RETENCAO_DIAS entre 1 e 3650.")

    @contextmanager
    def conectar(self):
        modo = conninfo_to_dict(self.url).get("sslmode")
        with psycopg.connect(self.url, sslmode=modo if modo in ("verify-ca", "verify-full") else "require", connect_timeout=8) as conn:
            yield conn

    def preparar(self):
        with self.conectar() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS cadastro_documentos_v1 (
                    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                    tipo VARCHAR(4) NOT NULL CHECK (tipo IN ('CPF', 'CNPJ')),
                    documento BYTEA NOT NULL,
                    enviado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    aviso TEXT NOT NULL
                )
            """)
            # Migração não destrutiva: os cadastros antigos continuam disponíveis.
            conn.execute("ALTER TABLE cadastro_documentos_v1 ADD COLUMN IF NOT EXISTS nome BYTEA")
            conn.execute("CREATE INDEX IF NOT EXISTS cadastro_documentos_data_idx ON cadastro_documentos_v1 (enviado_em DESC)")
            conn.execute("DELETE FROM cadastro_documentos_v1 WHERE enviado_em < %s",
                         (datetime.now(timezone.utc) - timedelta(days=self.dias),))

    def inserir(self, tipo, documento, aviso, nome):
        if not nome.strip():
            raise ValueError("Nome obrigatório.")
        cifrado = self.fernet.encrypt(documento.encode())
        nome_cifrado = self.fernet.encrypt(nome.encode())
        with self.conectar() as conn:
            conn.execute("INSERT INTO cadastro_documentos_v1 (tipo, documento, aviso, nome) VALUES (%s, %s, %s, %s)",
                         (tipo, cifrado, aviso, nome_cifrado))

    def listar(self, inicio, fim, tipo):
        with self.conectar() as conn:
            linhas = conn.execute("""
                SELECT id, tipo, documento, enviado_em, nome FROM cadastro_documentos_v1
                WHERE enviado_em >= %s AND enviado_em < %s AND (%s = 'Todos' OR tipo = %s)
                ORDER BY enviado_em DESC, id DESC
            """, (inicio, fim, tipo, tipo)).fetchall()
        return [
            (i, t, self.fernet.decrypt(bytes(d)).decode(), dt,
             self.fernet.decrypt(bytes(n)).decode() if n is not None else None)
            for i, t, d, dt, n in linhas
        ]

    def excluir(self, id_registro):
        with self.conectar() as conn:
            conn.execute("DELETE FROM cadastro_documentos_v1 WHERE id = %s", (id_registro,))
