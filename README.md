# Organizador de insumos

Projeto Python 3.12 para organizar insumos com grupos de revisão e uma árvore de famílias e subfamílias. Cada execução usa a planilha ou CSV como fonte de leitura e grava seu próprio Excel.

## Instalação no Windows

Abra o PowerShell na pasta `organizador-insumos`.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

## Executar

Use a amostra **sintética** incluída para conferir o fluxo.

```powershell
.\.venv\Scripts\organizar-insumos.exe processar ".\dados\entrada\amostra_sintetica.csv"
```

Para processar o relatório KOR712, use a configuração feita a partir dos cabeçalhos da aba `report name`.

```powershell
$arquivo = 'C:\Users\M171131\Desktop\CONVERSAO E CADASTRO\#INSUMOS E GRUPOS\KOR712 - Insumo.xlsx'
.\.venv\Scripts\organizar-insumos.exe processar $arquivo --config ".\config\kor712.toml"
```

Cada execução cria sua própria subpasta em `dados/saida`. Use `--saida` para escolher outra pasta. Os nomes das subpastas e os horários na auditoria usam UTC.

## Configurar outra base

Copie `config/regras.toml` e informe o caminho da cópia em `--config`.

- Em `[entrada]`, mapeie `descricao` ao cabeçalho da descrição. Os campos `codigo`, `unidade`, `origem` e `id` são opcionais. Retire os mapeamentos que sua base não tiver. Os cabeçalhos são comparados com caixa e acentos, após retirar espaços nas extremidades.
- Quando houver uma coluna de grupo de serviços, mapeie-a em `grupo_servico`. Unidade de fornecimento e grupo de serviços precisam coincidir para dois itens poderem integrar o mesmo grupo. Valores como `CHI`, `CHP`, `UN` e `M` são distintos. Quando a coluna de grupo está mapeada e uma linha não tem grupo preenchido, a linha fica como pendência individual.
- Mapeie `familia_codigo` para usar a coluna numérica de família da fonte. O código mais frequente entre linhas com a mesma descrição-base, unidade e grupo de serviços aparece na coluna editável `familia_codigo`. `ND`, `#N/A` e células vazias não votam. Em caso de empate ou falta de votos, preencha a célula em branco. O valor original e a contagem aparecem à direita na mesma linha.
- Para `.xlsx` ou `.xlsm`, use `abas` para selecionar uma ou mais planilhas. O padrão é a primeira planilha. `linha_cabecalho` é a posição do cabeçalho na aba ou no conjunto de registros do CSV, contando desde 1.
- Para CSV, ajuste `separador_csv` e `codificacao_csv`. A linha de origem é a primeira linha física do registro, inclusive quando uma célula de descrição contém quebras de linha.
- Use `revisar_sem_unidade = true` com uma coluna de unidade mapeada para manter essas linhas como pendências individuais. A configuração KOR712 usa esse recurso para as linhas que aparentam ser títulos de seção. Nessa base, `UND` está na coluna C e `GRUPO` na D.
- Configure remoções por expressões regulares e aliases em `[normalizacao]`. A comparação das regras usa o texto em maiúsculas, sem acentos, com espaços simples. As regras de remoção são executadas na ordem do TOML. Confirme que as referências de obra realmente seguem o padrão configurado antes de usá-lo em outra base.
- Em `[similaridade]`, `ativa = true` executa a Fase 2. Use `ignorar_medidas = true` para sugerir um representante quando as descrições só diferirem em medidas reconhecidas. Com `ignorar_medidas = false`, medidas diferentes impedem o agrupamento. Configurações da Fase 1 continuam funcionando sem a seção `[similaridade]`.
- Na raiz da configuração, `taxonomia = "taxonomia.toml"` ativa a Fase 3. O caminho é relativo à pasta do arquivo de configuração. Se copiar a configuração para outra pasta, copie também o dicionário ou aponte para o arquivo existente.

### Editar o dicionário

O dicionário inicial reúne termos observados na KOR712. Para cadastrar um nome oficial, acrescente uma família e seus termos de busca. Cadastre os subtipos com os termos completos como aparecem no início da descrição, incluindo o nome do objeto. O programa compara sem diferenciar caixa e acentos e prefere o termo cadastrado mais longo.

```toml
[familias."TERMINAL"]
termos = ["TERMINAL"]

[familias."TERMINAL".subfamilias]
"TERMINAL DE COMPRESSÃO" = ["TERMINAL DE COMPRESSÃO", "TERMINAL A COMPRESSÃO"]
```

Ao editar uma família existente, altere seu bloco atual. Use `prefixos` para remover somente expressões iniciais conhecidas para fins de classificação. A classificação atualizada entra em vigor na próxima execução.

Quando configurado, um ID de origem preenchido é preservado como texto e deve ser único. Caso contrário, o programa gera um ID pela combinação do caminho do arquivo, aba, linha e valores originais. Mover a base, reordenar linhas ou editar os valores pode mudar IDs gerados. Colunas de código são transportadas com o valor armazenado no Excel. Para preservar zeros iniciais que fazem parte do código, armazene o código como texto na fonte.

## Ler a revisão

O formato padrão gera a aba `insumos`, com uma linha por grupo, preenchida pelo representante. As primeiras colunas mostram família, subfamília, descrição-base, unidade e, quando disponível, o código da família. As linhas são ordenadas por família e subfamília. A descrição-base mostra o nome curto do subtipo cadastrado, com um detalhe de variação quando ele ajuda a distinguir grupos. Quando o subtipo ainda não foi reconhecido, o prefixo resumido termina em reticências se houver texto adicional. Use a descrição original e o motivo para revisar essas linhas.

A família numérica e a decisão humana são editáveis. A descrição original do representante, os votos e os vínculos à origem ficam na mesma aba. `quantidade_no_grupo` mostra quantos registros a linha representa. `linhas_originais` localiza todos esses registros na planilha de entrada. Os parâmetros e as contagens da execução ficam nas propriedades do arquivo.

### Exportação detalhada

Para consultar os pares, a auditoria ou a árvore agregada em abas, defina `formato_saida = "detalhada"` na raiz do TOML.

- `grupos_revisao` abre com os grupos a revisar e mostra a unidade e o grupo de serviços antes da descrição. Os grupos que diferem só em medidas vêm primeiro, com a sugestão `aprovar`. A coluna azul `decisao_humana` oferece `aprovar`, `separar`, `manter todos` e `revisar depois`. As decisões ficam na própria planilha nesta fase.
- `itens_processados` contém descrições originais e normalizadas, descrição-base, medidas reconhecidas, demais atributos, chaves, metadados e os vínculos ao grupo e ao representante.
- `auditoria` registra configuração e regras, versões, hashes SHA-256, contagens e os motivos e localizadores das linhas descartadas. Linhas vazias, descrições ausentes, não textuais ou com fórmulas/erros do Excel e registros CSV com número incorreto de campos são auditados. Um erro estrutural de CSV ou cabeçalho interrompe a execução com mensagem.
- `pares_candidatos` mostra as descrições-base comparadas, a pontuação, o método que gerou o par, os vetos e o resultado. O filtro da coluna `status` permite concentrar a revisão nas propostas e nos conflitos.
- `arvore` lista famílias, subfamílias e atributos de variação por grupo de serviço e unidade. A contagem de representantes usa os representantes propostos na revisão. Um insumo com família reconhecida e subtipo desconhecido aparece na árvore com a subfamília em branco. Insumos sem família aparecem em `pendencias`.
- `pendencias` reúne núcleos e subtipos desconhecidos, termos recorrentes, divergências na classificação dentro do mesmo grupo, conflitos técnicos e grupos de similaridade a revisar. Em `conflito técnico`, a quantidade conta os pares vetados associados ao grupo. Nas linhas de termos recorrentes, conta as ocorrências do termo.

As abas têm linhas uniformes de 12 pontos, equivalentes a 16 pixels a 96 dpi, sem quebra automática de texto. Se uma descrição longa estiver cortada na grade, selecione a célula para lê-la inteira na barra de fórmulas.

A chave do item guarda a descrição normalizada completa. A descrição-base retira medidas reconhecidas, como tensão, bitola, comprimento, área, volume, vazão e pressão. Códigos de modelo, material, unidade de fornecimento, corrente alternada ou contínua e contagem de condutores identificada em bitolas compostas continuam distintos. Uma descrição sem medidas declaradas fica separada de uma descrição com medidas quando a comparação depende dessa ausência.

O programa busca candidatos pelo núcleo de busca, por palavras raras, pelo fingerprint da descrição-base e por TF-IDF de caracteres em blocos de tamanho limitado. RapidFuzz pontua os pares candidatos. Toda combinação entre descrições-base de um grupo aproximado precisa passar pela comparação direta. Os limiares iniciais são provisórios. A aprovação automática de aproximações exige grafias explicitamente cadastradas em `grafias_equivalentes` e atributos compatíveis. Os arquivos TOML incluídos deixam essa lista vazia.

Decimais como `6,0` e `6.0` convergem para `6`. Um ponto seguido de exatamente três dígitos em um número como `7.500` é preservado pela ambiguidade com separadores de milhar. Formatos de polegada como `1.1/4"` e `1 1/4 POL` convergem para `5/4 POL`. As descrições originais permanecem disponíveis para a conferência técnica.

O representante usa, em ordem, a maior frequência da descrição original, o menor número de remoções configuradas e o menor ID em ordem lexicográfica. A árvore usa a classificação de cada item e conta o representante no ramo em que ele próprio foi classificado.

## Guardar e reaproveitar decisões

Salve a cópia revisada e importe-a com o comando abaixo. A planilha e a base de origem são usadas para leitura. O programa confere a versão da base antes de vincular as linhas originais às decisões.

```powershell
.\.venv\Scripts\organizar-insumos.exe importar-revisao 'C:\caminho\revisao_insumos.xlsx'
```

O banco padrão é `dados/memoria.sqlite3`. Reimportar o mesmo arquivo mantém uma única cópia das decisões. Nas versões atuais da planilha, alterações de família ou grupo podem ser importadas mesmo com a decisão vazia. Para trocar o representante, informe seu código ou ID em `representante_escolhido`. Use `separar` para desfazer um agrupamento e revisar os membros individualmente.

Na próxima execução, passe `--catalogo` ao comando `processar` para gerar um Excel adicional de uma aba com os itens aprovados. Cada linha contém um nome genérico e uma descrição original representativa. Unidade, grupo de serviço e código de família separam as linhas. A seção `[nomes_consolidados]` cadastra nomes abrangentes, como `BOMBA CENTRÍFUGA` para bombas horizontais, radiais ou com diferentes números de polos. O nome final omite conectivos como `DE`, `PARA`, `COM` e `EM`. Abraçadeiras tipo U e tipo Ômega em ferro galvanizado aparecem como `ME - ABRAÇADEIRA FERRO GALVANIZADO`. Quando falta uma classificação, a limpeza retira complementos reconhecidos e mantém as palavras do nome sem corte fixo ou reticências. As variantes podem ser consultadas em `linhas_originais`.

A busca de candidatos usa TF-IDF de caracteres e combinações de até três palavras, com RapidFuzz para ordenar as semelhanças. As comparações preservam unidade, grupo de serviço, negações como `SEM` e códigos de tipo.

A revisão mostra os grupos sem aprovação. Possíveis uniões com grupos aprovados aparecem no motivo para você conferir. Você pode usar o mesmo banco para comparar outra base com as descrições e variantes já aprovadas. Para trabalhar com outro banco, use `--memoria` nos dois comandos.

Para confirmar uma união na mesma aba, coloque em `unir_com` o `id_grupo` de destino. Unidade e grupo de serviço precisam coincidir. Resolva códigos de família divergentes antes de importar a revisão.

### Revisar uma seleção com outra IA

Ao gerar o catálogo, abra o link **Abrir assistente IA** na primeira linha do Excel ou o arquivo `abrir_assistente_ia.html` da mesma pasta. Use a busca e os filtros para localizar itens. Marque manualmente apenas as linhas do lote e clique em **Copiar prompt e itens marcados**. O prompt inclui descrição-base, família e grupo de serviço.

Para selecionar um intervalo, marque a primeira linha e clique na última com **Shift**. Também é possível clicar em **Marcar intervalo** depois de marcar a primeira linha e então clicar na última. A seleção pega apenas as linhas disponíveis entre os extremos na lista visível.

Ao copiar um prompt, a seleção vira um lote pendente e a lista fica disponível para marcar outros itens. Quando as respostas chegarem, escolha o lote em **Lote da resposta**, cole, confira e cadastre. Para respostas já prontas que ainda não entraram na fila, marque as linhas correspondentes e escolha **Seleção atual**. O assistente confere descrição, família e grupo. Respostas antigas com unidade também podem ser coladas. Confira se o sentido das descrições cobre todos os itens marcados antes de cadastrar.

O prompt pede uma linha por tipo geral de insumo, com uma descrição que começa pelo nome do grupo e enumera as variantes encontradas. Por exemplo, uma linha de abraçadeiras pode compreender abraçadeiras guia e porta-bandeira. Adaptadores continuam em uma linha própria, mesmo com a mesma família e grupo.

Para consolidar resultados anteriores, abra **Consolidar novamente lotes já cadastrados**, marque um ou mais lotes e copie o prompt. A IA recebe as descrições cadastradas e as descrições de origem para recuperar variantes, junto com família e grupo. Quando você cadastrar a nova resposta, ela reúne os lotes escolhidos em um único registro.

A lista **Itens restantes** mostra as linhas que ainda não fazem parte de um lote cadastrado ou pendente. Para retirar um lote da fila sem cadastrá-lo, use **Liberar itens do lote**.

Os registros ficam no armazenamento local do navegador. Baixe o backup JSON para guardar uma cópia ou recuperar os lotes em outro navegador. **Baixar todos os lotes (Excel)** gera um único arquivo `.xlsx` de uma aba, com descrição, família e grupo. Descrições idênticas dentro da mesma família e grupo aparecem uma vez.

## Verificar

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check
.\.venv\Scripts\ruff.exe format --check
```
