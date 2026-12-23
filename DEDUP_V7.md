# Seleção por acontecimento e preparação V7

A coleta reserva até quatro pautas por dia no horário de São Paulo. A preparação local transforma pautas com texto suficiente em roteiros. As duas etapas usam a biblioteca padrão do Python 3.12. Não há API paga, download de modelo, postagem ou renderização no código.

## Como reproduzir sem rede

Na raiz da proposta, use uma pasta de saída que ainda não existe.

```sh
python -B -m unittest discover -s tests -v
python -B tests/replay.py simulacao
```

O primeiro comando executa os testes em pastas temporárias. O segundo cria duas simulações. Em `isolado`, o roteiro de cada uma das quatro pautas vem do arquivo de exemplos escrito para este lote. Em `dia`, a rodada anterior preenche as quatro vagas e a rodada seguinte encontra a cota esgotada. O simulador substitui os downloads por XML montado com os campos arquivados. As descrições são os resumos salvos nos jobs, que podem ter cortes. Os feeds completos e a lista de candidatos rejeitados não estão nos commits.

## O que entra na fila

1. A coleta mantém os filtros de idade, data, conteúdo e pontuação. URLs iguais após remover fragmentos e rastreadores identificam a mesma página. Parâmetros como `id` continuam valendo.
2. O coletor compara títulos e resumos em uma janela de 72 horas entre publicações. Normaliza acentos, termos equivalentes e siglas. Exige termos em comum, preserva números de missão e separa algumas ações incompatíveis. Categorias distintas podem apontar para o mesmo fato. A regra é aproximada e pode perder paráfrases ou agrupar notícias parecidas demais.
3. A ordem usa pontuação, prioridade para domínio governamental dos EUA em empate, data mais recente e critérios textuais. Cada matéria é comparada à principal do grupo. Fontes adicionais ficam em `sources`, com o material original em `source_material`. Os campos `source` e `source_url` identificam a principal. O coletor pode acrescentar uma fonte posterior a um job aberto sem reescrever sua narração. Jobs concluídos ficam intactos.
4. Só depois do agrupamento entra o limite por execução, respeitando as vagas do dia. A primeira execução pode usar as quatro. O coletor procura os próximos grupos válidos e não marca como vistos os que não couberam. Se faltarem pautas, outra execução pode completar as vagas. Não há repetição forçada.
5. O histórico de títulos mantém o mapa de hash para data em `seen.json`. Os arquivos `job_[0-9]*.json` na raiz são o histórico de eventos e a contagem da cota. Preserve os arquivos no repositório ao processá-los. Arquivar ou excluir os jobs fora da raiz pode perder essa contagem e a comparação de paráfrases. Em caso de interrupção entre as gravações, o coletor recupera os títulos dos novos jobs. O workflow serializa as execuções por referência. Evite dois processos locais escrevendo simultaneamente nessa mesma pasta.
6. Os dez arquivos antigos de 22/12 continuam como estavam. O patch não inclui migração, exclusão de duplicatas antigas ou alteração no histórico existente.

## Preparação local

O workflow usa `python -B research.py` para pesquisar e reservar pautas. A mudança de comportamento é intencional. Em vez de aprovar uma narração misturada com o RSS em inglês, o coletor guarda o material como `pending_editorial`. Em uma cópia local da fila, a preparação usa uma das duas opções abaixo.

- Para textos escritos em português, use `python -B prepare_v7.py --root PASTA_DA_FILA --drafts ARQUIVO.json`. O arquivo de exemplo `tests/fixtures/roteiros.json` define o formato por hash do título. Ele serve apenas para a simulação isolada de 22/12. Cada fato inclui um trecho literal de apoio. Uma das matérias da ISS sozinha não sustenta o texto combinado.
- Para um modelo gratuito já instalado com interface compatível, configure `EDITORIAL_LLM_URL` com o endereço local de chat, por exemplo `http://127.0.0.1:8080/v1/chat/completions`, e `EDITORIAL_MODEL` com o nome do modelo. Execute `python -B prepare_v7.py --root PASTA_DA_FILA`. O cliente aceita apenas loopback. O teste dessa integração usa uma resposta simulada. Não há servidor ou modelo embutido.

Somente os pendentes são processados. Os textos aprovados recebem `ready_for_production`, usado pelo gerador original. O contrato antigo em `LOCAL_WORKER.md` cita `queued`. Um worker que só aceite esse estado precisa de adaptação para consumir os roteiros. Um rascunho ausente ou reprovado permanece pendente e ocupa a vaga do acontecimento. É possível corrigir o texto e repetir a preparação sobre o mesmo job. A validação confere campos, trechos, duração e indícios de idioma. Ela não garante que toda inferência do texto esteja correta. Revise o conteúdo antes da produção.

O padrão V7 mantém oito cenas de maquete isométrica diurna sem apresentador, falas em português, plano de 45 segundos, 9:16, 30 fps, voz pt-BR, legendas adaptativas, alvo de −14,2 LUFS e publicação desativada. O áudio e o vídeo finais ainda exigem medição. O limite diário se refere aos jobs de pesquisa, não à quantidade renderizada.
