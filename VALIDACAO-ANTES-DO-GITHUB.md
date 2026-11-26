# Validação antes de publicar a revisão v0.5

Estado atual e pendências: veja [critérios de entrega](ENTREGA-E-LIMITACOES.md) e [instruções](README.md).

```bash
PYTHONPATH=api .venv/bin/python -m pytest -q api/tests
IYP_STORAGE_DIR=/caminho/ao/pai-de-data docker compose config --quiet
./scripts/testar_integracao.sh
python3 scripts/testar_atualizacao.py
./scripts/iniciar.sh
python3 scripts/validar_entrega.py --repeticoes 3
git diff --check
git status --short
```

Não incluir `.env`, dados, dumps ou relatórios de execução no Git. O validador deve produzir `aprovado=true` no cenário de demonstração; qualquer erro ou resultado vazio exige análise, não edição manual do relatório. Não afirmar que uma importação/atualização foi validada sem executá-la de verdade.
