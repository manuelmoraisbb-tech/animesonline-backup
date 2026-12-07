#!/usr/bin/env python3

import argparse
import stat
import shutil
import sys
import zipfile
from pathlib import Path, PurePosixPath


def dentro_da_pasta(caminho: Path, pasta: Path) -> bool:
    try:
        caminho.relative_to(pasta)
        return True
    except ValueError:
        return False


def extrair_zip(arquivo_zip: Path, pasta_destino: Path) -> int:
    quantidade = 0

    with zipfile.ZipFile(arquivo_zip) as zip_file:
        for item in zip_file.infolist():
            nome = item.filename

            if "\\" in nome:
                raise ValueError(f"Caminho inválido: {nome}")

            caminho_zip = PurePosixPath(nome)

            if caminho_zip.is_absolute() or ".." in caminho_zip.parts:
                raise ValueError(f"Caminho inseguro: {nome}")

            # Impede um link simbólico dentro do ZIP.
            modo = item.external_attr >> 16
            if stat.S_ISLNK(modo):
                raise ValueError(f"Link simbólico não permitido: {nome}")

            destino = pasta_destino.joinpath(*caminho_zip.parts).resolve()

            if not dentro_da_pasta(destino, pasta_destino.resolve()):
                raise ValueError(f"Arquivo fora da pasta principal: {nome}")

            if item.is_dir():
                destino.mkdir(parents=True, exist_ok=True)
                continue

            destino.parent.mkdir(parents=True, exist_ok=True)

            with zip_file.open(item) as origem:
                with destino.open("wb") as destino_arquivo:
                    shutil.copyfileobj(origem, destino_arquivo)

            quantidade += 1

    return quantidade


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Extrai os ZIPs diretamente na raiz do projeto."
    )
    parser.add_argument(
        "--raiz",
        type=Path,
        default=Path("."),
        help="Pasta principal do projeto.",
    )
    args = parser.argv if hasattr(parser, "argv") else None

    argumentos = parser.parse_args()

    raiz = argumentos.raiz.resolve()

    if not raiz.is_dir():
        print(f"Erro: pasta inexistente: {raiz}", file=sys.stderr)
        return 1

    arquivos_zip = sorted(
        caminho
        for caminho in raiz.rglob("*")
        if caminho.is_file()
        and caminho.suffix.lower() == ".zip"
        and ".git" not in caminho.relative_to(raiz).parts
    )

    if not arquivos_zip:
        print("Nenhum arquivo ZIP encontrado.")
        return 0

    for arquivo_zip in arquivos_zip:
        try:
            print(f"Extraindo {arquivo_zip.relative_to(raiz)}...")
            quantidade = extrair_zip(arquivo_zip, raiz)
            print(f"  {quantidade} arquivo(s) colocado(s) na pasta principal.")
        except (OSError, zipfile.BadZipFile, ValueError) as erro:
            print(
                f"Erro ao extrair {arquivo_zip.relative_to(raiz)}: {erro}",
                file=sys.stderr,
            )
            return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
