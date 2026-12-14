# Gerador de CIOT

Emite o CIOT direto no WebService PEF da ANTT (Documento de Contrato de Serviço v1.2),
usando o certificado A1 da empresa e o XML do frete (CT-e, MDF-e ou NF-e).

Roda no seu computador como um programa do Windows (`GeradorCIOT.exe`). A tela abre como um aplicativo,
em janela própria (PWA), sem abas nem barra de endereço. Não precisa instalar Python nem nada mais.

![Tela principal](docs/prints/1-tela-principal.png)

> Os prints usam empresas e CNPJs fictícios.

## Instalação

1. Baixe o `GeradorCIOT.exe` da [última versão](../../releases/latest).
2. Coloque o arquivo onde preferir, por exemplo em `C:\GeradorCIOT` ou na Área de Trabalho.
   O histórico, os logs e as configurações ficam em `%LOCALAPPDATA%\GeradorCIOT`, não ao lado do .exe
   (veja [Onde ficam os dados](#onde-ficam-os-dados)).
3. Dê dois cliques no `GeradorCIOT.exe`. A tela abre numa janela de aplicativo, com o ícone do CIOT.
   **Fechar essa janela encerra o programa** (alguns segundos depois).
4. Para abrir mais rápido, clique com o botão direito no `GeradorCIOT.exe` e escolha
   **Fixar na barra de tarefas** ou **Fixar em Iniciar**.

Na primeira vez, o Windows pode mostrar **"O Windows protegeu o computador"** (SmartScreen). Isso acontece
com qualquer programa sem assinatura digital paga. Clique em **Mais informações → Executar assim mesmo**.
Se o antivírus reclamar, confira o SHA-256 do arquivo com o publicado na página da versão
(`SHA256SUMS.txt`) e adicione a pasta às exceções.

Abrir o .exe de novo com o programa já aberto só abre outra janela da tela: não abre um segundo programa.

### Como funciona a janela (PWA)

O .exe é o "motor": ele guarda o certificado na memória e conversa com a ANTT. A tela é um PWA servido por
ele em `http://127.0.0.1:8765` e aberta no modo aplicativo do Chrome ou do Edge (o Edge já vem no
Windows). A tela avisa o .exe que continua aberta; quando a última janela fecha, o .exe encerra sozinho.

Dá para instalar a tela pelo menu do Chrome/Edge (**Instalar Gerador de CIOT**), mas esse atalho só funciona
com o .exe aberto. Se o .exe estiver fechado, a tela mostra o aviso para abri-lo e volta sozinha quando ele
abrir. Por isso o atalho recomendado é o do próprio `GeradorCIOT.exe`.

Se preferir abrir numa aba comum do navegador, defina a variável de ambiente `CIOT_JANELA=navegador`.

## Como usar

1. Carregue o certificado (.pfx/.p12) e informe a senha.
2. Arraste o XML do frete. Os campos são preenchidos com os dados do XML:
   - O **emissor** do CT-e/MDF-e vira o **contratado**: a transportadora que declara o CIOT e recebe o frete.
     O certificado precisa ser dessa empresa.
   - O **tomador** vira o **contratante** (toma3/toma4 no CT-e, infContratante no MDF-e).
   - As duplicatas da fatura do CT-e viram as parcelas do pagamento.
3. Complete o que faltar: placas e eixos, distância, NCM e dados bancários. Para não digitar a conta de
   recebimento toda vez, use "Salvar forma e conta de recebimento como padrão".
   Os campos opcionais ficam na gaveta **Campos opcionais**, no fim do formulário: RNTRC do tomador e dos
   veículos de terceiros, CEP ou coordenadas, código do pagamento e contingência.
4. Na carga lotação, o **piso mínimo de frete** é calculado sozinho na calculadora oficial da ANTT
   (calculadorafrete.antt.gov.br). O cálculo usa o tipo de carga, a soma dos eixos dos veículos, a distância
   e os indicadores (composição veicular, alto desempenho, retorno vazio). Se o frete estiver abaixo do piso,
   a tela avisa e oferece o botão para usar o valor do piso. O pedágio, quando houver, deve ser somado.
5. Clique em **Emitir CIOT**. Para conferir ou ajustar o JSON antes, use **Ver e editar JSON antes de enviar**.

O ambiente (Homologação ou Produção) é escolhido no topo da tela. O padrão é Homologação.

![Formulário completo](docs/prints/2-formulario-completo.png)

### Histórico e comprovante

Todo CIOT emitido fica no histórico. Por ele dá para consultar, cancelar, encerrar e imprimir o comprovante.

![Histórico](docs/prints/3-historico.png)

![Comprovante](docs/prints/5-comprovante.png)

## Atualizações

Clique no número da versão, no canto superior direito, para abrir **Versão e atualizações**.

![Atualizações](docs/prints/4-atualizacoes.png)

- **Atualização automática (opcional, desligada no início).** Marque *Baixar e instalar atualizações
  automaticamente*. A cada abertura o programa procura uma versão nova nas
  [Releases](../../releases) deste repositório e baixa em segundo plano. Quando terminar, aparece a faixa
  amarela **Instalar e reiniciar**. Se você não clicar, ela é instalada sozinha na próxima vez que abrir o
  programa.
- **Manual.** Com a opção desligada, o programa não acessa o GitHub. Use **Procurar agora** quando quiser,
  ou baixe o .exe novo da página de Releases e substitua o antigo.

Como funciona por dentro:

1. Consulta a API pública do GitHub (`releases/latest`) e compara a versão.
2. Baixa o `GeradorCIOT.exe` novo como `GeradorCIOT.exe.novo` e confere o **SHA-256** publicado pelo GitHub.
   Arquivo que não confere é apagado.
3. Ao reiniciar, renomeia o .exe em uso para `GeradorCIOT.exe.antigo`, coloca o novo no lugar e abre.
   Se algo falhar, desfaz a troca e continua na versão atual. O `.antigo` é apagado na abertura seguinte.
4. A pasta de dados não é tocada: histórico, logs e configurações continuam.

Depois de atualizar, carregue o certificado de novo (ele nunca é gravado em disco).

## Como funciona

- **Código da operação (12 posições):** vem do mesmo gerador oficial que a `GeradorCIOTShared.dll` da ANTT usa.
- **Declaração:** é enviada para `pefServices/api/DeclaracaoOperacaoTransporte` com TLS mútuo, usando o certificado da empresa.
- **CIOT completo:** a ANTT devolve o código verificador de 4 dígitos, que forma o CIOT de 16 dígitos.

Por que não é um site (GitHub Pages): a ANTT exige TLS mútuo com o certificado A1, e o navegador não
consegue usar um .pfx carregado por uma página para isso. Por isso o programa roda no computador.

## Onde ficam os dados

Em `%LOCALAPPDATA%\GeradorCIOT`, ou seja, `C:\Users\<seu usuário>\AppData\Local\GeradorCIOT`.
O caminho aparece na tela **Versão e atualizações** (clique no número da versão), com o botão **Abrir pasta**.
Cada usuário do Windows tem o seu histórico. Para fazer backup, copie essa pasta.

- `historico.json`: CIOTs emitidos
- `logs/`: JSON enviado e resposta da ANTT de cada chamada (útil para suporte)
- `programa.log`: mensagens do programa (abertura, atualizações, erros)
- `config.json`: ambiente, conta de recebimento padrão e atualização automática

Até a versão 1.0.0 os dados ficavam numa pasta `dados` ao lado do .exe (ou do código-fonte). Na primeira
abertura da versão 1.1.0 eles são movidos sozinhos para a pasta nova, e a pasta antiga fica só com um
`LEIA-ME.txt` dizendo para onde foram.

O certificado fica só na memória. Ele não é gravado em disco, então é preciso carregá-lo de novo
sempre que o programa for reiniciado. O servidor só aceita conexões do próprio computador.

## Requisitos da ANTT

- O certificado precisa ser ICP-Brasil e-CNPJ (A1), com uso para "Autenticação Cliente".
- O certificado precisa estar **cadastrado previamente na ANTT** para o PEF. Sem isso, a ANTT responde
  `403.16 - client certificate not trusted`.
- A empresa precisa ter RNTRC ativo (regra C1).
- A ANTT só libera produção depois que a empresa testar em homologação.
- Pagamento por cartão pré-pago (tipo 1) só é aceito para Instituições de Pagamento (B118).
  "Outros" (tipo 5) não é aceito para TAC (B100).

A especificação da ANTT está em [docs/dcs_pef_v1-2.pdf](docs/dcs_pef_v1-2.pdf).

---

## Para desenvolvedores

### Rodar pelo código-fonte

Precisa do [uv](https://docs.astral.sh/uv/). Rode:

```
uv run python -m app
```

### Gerar o .exe na sua máquina (Windows)

```
uv sync --group build
uv run pyinstaller GeradorCIOT.spec --noconfirm
```

O arquivo sai em `dist\GeradorCIOT.exe`.

### Publicar uma versão nova

O GitHub Actions ([.github/workflows/build.yml](.github/workflows/build.yml)) compila e testa o .exe no
Windows a cada push. Para lançar uma versão:

1. Mude a versão em [app/versao.py](app/versao.py), por exemplo `VERSAO = "1.0.1"`.
2. Faça o commit e o push na `main`.

O build vê que ainda não existe a tag `v1.0.1`, cria a tag e publica a Release com o `GeradorCIOT.exe` e o
`SHA256SUMS.txt`. Os programas instalados com a atualização automática ligada pegam essa versão sozinhos.
Enviar uma tag `vX.Y.Z` também publica (a versão vem da tag).

Escreva o que mudou na descrição da Release: ela aparece na tela de atualizações.

### Variáveis de ambiente

| Variável | Para quê |
| --- | --- |
| `CIOT_PORTA` | Porta local (padrão 8765) |
| `CIOT_SEM_NAVEGADOR=1` | Não abre a tela ao iniciar |
| `CIOT_JANELA=navegador` | Abre a tela numa aba comum em vez da janela de aplicativo |
| `CIOT_ENCERRAR_SOZINHO=1` | Pelo código-fonte, encerra quando a tela fecha (o .exe sempre faz isso) |
| `CIOT_DADOS` | Outra pasta para os dados (em vez de `%LOCALAPPDATA%\GeradorCIOT`) |
| `CIOT_GERADOR_CHAVE` | Chave do gerador oficial do código CIOT |
| `CIOT_ATU_URL` | Endereço alternativo da consulta de versão (para testar o atualizador) |
