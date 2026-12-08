# scripts/compress_json.py
# Comprime JSON para ZIP sem alterar o JSON original.
# Só LÊ o .json e cria um .zip ao lado.

import zipfile
import os
from pathlib import Path

# Raiz do repo
ROOT = Path(__file__).resolve().parent.parent

# Pastas para ignorar
IGNORAR = {".git", ".github", "__pycache__", "node_modules", ".venv"}

def deve_ignorar(path: Path):
    return any(part in IGNORAR for part in path.parts)

def comprimir_para_zip(caminho: Path):
    """Cria caminho.json.zip com o JSON dentro, sem tocar no original"""
    try:
        # Nome do zip: backup.json -> backup.json.zip
        zip_path = Path(str(caminho) + ".zip")

        # ZIP_DEFLATED = compressão ZIP normal, nível 9 = máxima
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            # arcname = nome do ficheiro dentro do zip, só o nome, sem pastas
            # Ex: dentro do backup.json.zip vai estar só "backup.json"
            z.write(caminho, arcname=caminho.name)

        original = caminho.stat().st_size
        comprimido = zip_path.stat().st_size
        poupado = 100 - (comprimido / original * 100) if original > 0 else 0

        print(f"✅ {caminho.relative_to(ROOT)} -> {zip_path.name}: {original} bytes -> {comprimido} bytes (-{poupado:.1f}%)")
        print(f"   Original intacto, não foi alterado.")
        return True

    except Exception as e:
        print(f"❌ Erro em {caminho}: {e}")
        return False

def main():
    print("=== COMPRESSÃO JSON -> ZIP (SEM ALTERAR JSON) ===")
    total = 0
    sucesso = 0

    for caminho in ROOT.rglob("*.json"):
        if deve_ignorar(caminho):
            continue
        # Ignora ficheiros que já são zip ou que já estão dentro de zip
        if str(caminho).endswith(".zip"):
            continue
        # Ignora o relatório se existir
        if caminho.name == "compressao_relatorio.json":
            continue

        total += 1
        if comprimir_para_zip(caminho):
            sucesso += 1

    print(f"\n=== FIM: {sucesso}/{total} ficheiros comprimidos para ZIP ===")
    print("JSONs originais não foram alterados.")

if __name__ == "__main__":
    main()
