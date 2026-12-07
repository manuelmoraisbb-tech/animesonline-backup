name: Extrair app ZIP na pasta principal

on:
  workflow_dispatch:
  push:
    paths:
      - "**/*.zip"

permissions:
  contents: write
  

jobs:
  extrair:
    runs-on: ubuntu-latest
    timeout-minutes: 20

    steps:
      - name: Baixar o projeto
        uses: actions/checkout@v4

      - name: Configurar Python
        uses: actions/setup-python@v5
        with:
          python-version: "3.12"

      - name: Extrair todos os ZIPs na raiz
        run: |
          python scripts/unzip_project.py --raiz .

      - name: Guardar alterações no repositório
        run: |
          git config user.name "github-actions[bot]"
          git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
          git add -A
          git diff --cached --quiet && exit 0
          git commit -m "Extrair arquivos dos ZIPs na pasta principal"
          git push
