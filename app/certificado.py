"""Carga do certificado digital A1 (.pfx/.p12) e criação do contexto TLS mútuo."""

from __future__ import annotations

import os
import re
import ssl
import tempfile
from dataclasses import dataclass
from datetime import datetime

from cryptography import x509
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    pkcs12,
)
from cryptography.x509.oid import ExtensionOID, NameOID

OID_CNPJ = "2.16.76.1.3.3"  # ICP-Brasil: CNPJ da pessoa jurídica titular
OID_CPF_PJ_RESP = "2.16.76.1.3.4"  # dados do responsável (contém CPF)


class ErroCertificado(Exception):
    pass


@dataclass
class Certificado:
    titular: str
    cnpj: str
    emissor: str
    validade_inicio: datetime
    validade_fim: datetime
    _cert_pem: bytes
    _key_pem: bytes

    def resumo(self) -> dict:
        return {
            "titular": self.titular,
            "cnpj": self.cnpj,
            "emissor": self.emissor,
            "validade_inicio": self.validade_inicio.strftime("%d/%m/%Y"),
            "validade_fim": self.validade_fim.strftime("%d/%m/%Y"),
            "vencido": datetime.now(self.validade_fim.tzinfo) > self.validade_fim,
        }

    def ssl_context(self) -> ssl.SSLContext:
        """Contexto TLS 1.2+ com autenticação mútua usando o certificado da empresa."""
        ctx = ssl.create_default_context()
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        # load_cert_chain só aceita caminhos: grava em arquivos temporários e apaga em seguida.
        cert_fd, cert_path = tempfile.mkstemp(suffix=".pem")
        key_fd, key_path = tempfile.mkstemp(suffix=".pem")
        try:
            with os.fdopen(cert_fd, "wb") as f:
                f.write(self._cert_pem)
            with os.fdopen(key_fd, "wb") as f:
                f.write(self._key_pem)
            ctx.load_cert_chain(cert_path, key_path)
        finally:
            for p in (cert_path, key_path):
                try:
                    os.remove(p)
                except OSError:
                    pass
        return ctx


def _nome(cert: x509.Certificate, oid) -> str:
    attrs = cert.subject.get_attributes_for_oid(oid)
    return attrs[0].value if attrs else ""


def _cnpj_do_certificado(cert: x509.Certificate) -> str:
    # 1) otherName 2.16.76.1.3.3 no SubjectAlternativeName
    try:
        san = cert.extensions.get_extension_for_oid(ExtensionOID.SUBJECT_ALTERNATIVE_NAME).value
        for other in san.get_values_for_type(x509.OtherName):
            if other.type_id.dotted_string == OID_CNPJ:
                texto = other.value.decode("latin-1", errors="ignore")
                m = re.search(r"[0-9A-Z]{12}\d{2}", texto)
                if m:
                    return m.group(0)
    except x509.ExtensionNotFound:
        pass
    # 2) CN no formato "RAZAO SOCIAL:12345678000199"
    cn = _nome(cert, NameOID.COMMON_NAME)
    m = re.search(r":\s*([0-9A-Z]{12}\d{2})\s*$", cn)
    if m:
        return m.group(1)
    m = re.search(r"\b(\d{14})\b", cn)
    if m:
        return m.group(1)
    return ""


def carregar_pfx(dados: bytes, senha: str) -> Certificado:
    try:
        chave, cert, cadeia = pkcs12.load_key_and_certificates(
            dados, senha.encode("utf-8") if senha else None
        )
    except ValueError as e:
        raise ErroCertificado(
            "Não foi possível abrir o certificado. Confira a senha e se o arquivo é .pfx/.p12."
        ) from e
    if cert is None or chave is None:
        raise ErroCertificado("O arquivo não contém certificado e chave privada (precisa ser A1).")

    cert_pem = cert.public_bytes(Encoding.PEM)
    for c in cadeia or []:
        cert_pem += c.public_bytes(Encoding.PEM)
    key_pem = chave.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption())

    cn = _nome(cert, NameOID.COMMON_NAME)
    titular = cn.split(":")[0].strip() or cn
    emissor_attrs = cert.issuer.get_attributes_for_oid(NameOID.COMMON_NAME)
    emissor = emissor_attrs[0].value if emissor_attrs else cert.issuer.rfc4514_string()

    cnpj = _cnpj_do_certificado(cert)
    if not cnpj:
        raise ErroCertificado(
            "CNPJ não encontrado no certificado. A ANTT exige certificado ICP-Brasil de pessoa jurídica (e-CNPJ)."
        )

    return Certificado(
        titular=titular,
        cnpj=cnpj,
        emissor=emissor,
        validade_inicio=cert.not_valid_before_utc,
        validade_fim=cert.not_valid_after_utc,
        _cert_pem=cert_pem,
        _key_pem=key_pem,
    )
