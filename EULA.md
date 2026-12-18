# Contrato de Licença de Usuário Final (EULA) e Termos de Diagnóstico Técnico

**Versão do termo:** v2

- **Software:** [Nome do Software / Launcher]
- **Desenvolvedor e controlador dos dados:** [Nome ou razão social], [CPF/CNPJ], [endereço]
- **Encarregado (contato de privacidade):** [Nome], [e-mail]
- **Última atualização:** [Data]

Ao instalar, abrir ou utilizar o [Nome do Software], você ("Usuário") concorda com este Contrato de Licença de Usuário Final ("EULA"). O tratamento de dados descrito aqui segue a Lei nº 13.709/2018 (LGPD).

## 1. Licença de uso

O Desenvolvedor concede ao Usuário uma licença pessoal, gratuita [ou: onerosa], não exclusiva e intransferível para usar o Software. É proibido revender, sublicenciar, fazer engenharia reversa para fins de fraude ou distribuir versões modificadas sem autorização.

## 2. Finalidade do diagnóstico

O Software inclui um módulo de diagnóstico técnico. Ele serve só para identificar erros de execução, conflitos de software, falhas de desempenho e problemas de compatibilidade de hardware ou drivers, permitindo corrigir bugs e manter o Software funcionando.

## 3. Como funciona o envio (sempre manual)

- O Software **não coleta nem envia nada na abertura nem em segundo plano**. A coleta técnica só acontece quando o Usuário abre a tela "Enviar relatório de erro".
- O Usuário **vê o texto completo do relatório antes de enviar**. O que é enviado é exatamente o texto mostrado (o Software confere isso por um código de verificação) e só sai depois de o Usuário descrever o problema e clicar em enviar.
- O relatório vai como um arquivo de texto anexo (relatorio-XXXXXXXX.txt), com um resumo curto na mensagem.
- Para evitar abuso, cada instalação pode enviar no máximo 1 relatório a cada 30 segundos e 5 por dia.

## 4. Base legal

O diagnóstico técnico é feito com base no legítimo interesse do Desenvolvedor em manter o Software seguro e funcional (art. 7º, IX, da LGPD) e na execução deste contrato (art. 7º, V). Como o envio só ocorre por ação do Usuário depois de ver o conteúdo, ele também decorre da vontade do Usuário (art. 7º, I). O Usuário pode desligar a coleta extra e o envio de diagnósticos a qualquer momento, conforme a seção 9.

## 5. Dados técnicos que podem constar no relatório

- **Hardware e desempenho:** modelo da placa de vídeo e versão do driver gráfico, modelo do processador, quantidade de núcleos, arquitetura (32/64 bits), memória RAM total e livre, espaço livre em disco da pasta do jogo.
- **Sistema operacional:** nome, versão e compilação (build) do sistema, idioma/região e arquitetura.
- **Bibliotecas e integridade:** versão do Java do próprio Software, presença de Vulkan e DirectX, versão do WebView2, e a lista (nomes relativos) de arquivos do Software e do pacote de mods que estão faltando ou diferentes do esperado.
- **Conflitos:** o Software compara, no próprio computador do Usuário, a lista de processos em execução com uma lista fixa de programas que sabidamente causam conflito (overlays, gravadores de tela, antivírus de terceiros). **Apenas os nomes que coincidirem com essa lista são enviados; a lista de processos nunca é enviada.**
- **Rede:** tempo de resposta (em milissegundos) até os endereços usados pelo Software (hospedagem dos arquivos do launcher, dos arquivos do Minecraft, do NeoForge e do servidor do jogo), sem registrar o conteúdo das conexões.
- **Jogo:** quantidade de mods, versão do pacote de mods e do launcher, memória configurada (-Xmx/-Xms) e argumentos da JVM sem caminhos de pastas.
- **Logs e erros:** apenas linhas de erro e aviso do log do jogo, descrição e primeiras linhas da pilha do último relatório de travamento (crash-report), código HTTP e tipo do erro de download (endereço sem parâmetros e sem chaves de acesso) e valores de verificação (sha1) esperados e recebidos.
- **Variáveis de ambiente:** somente JAVA_HOME e PATH, e do PATH apenas pastas ligadas a Java, Vulkan e placa de vídeo, nunca pastas pessoais. O ambiente completo nunca é lido.
- **Identificador da instalação:** um número **aleatório** gerado pelo Software neste computador (não é calculado a partir de hardware, nome, rede ou conta). Só os 8 primeiros caracteres vão no relatório, para agrupar relatórios da mesma instalação. O Usuário pode gerar outro a qualquer momento ("Apagar meu ID").
- **Endereço IP:** o Desenvolvedor não coleta nem grava o IP do Usuário. Porém o envio chega ao Desenvolvedor por meio do serviço de mensagens Discord (seção 8), que, como qualquer serviço de internet, recebe o IP de origem da conexão e o trata conforme a própria política. O IP não é incluído no texto do relatório.
- **Descrição do Usuário:** o texto que o Usuário digita para explicar o problema (também filtrado contra e-mails, endereços e senhas, mas o Usuário deve evitar escrever dados pessoais).

## 6. Minimização e anonimização

Antes de mostrar o relatório ao Usuário, o Software monta o texto somente com campos conhecidos (lista de permitidos) e remove ou substitui: nome de usuário do sistema (em todas as formas, como C:\Users\nome ou /home/nome), nome do computador e domínio, nicks e contas do jogo, UUID, endereços IPv4 e IPv6, endereços MAC, e-mails, chaves/tokens/senhas (inclusive em argumentos da linha de comando), textos longos que pareçam segredo e parâmetros de endereços web. Caminhos aparecem relativos à pasta do jogo ou como "~". O relatório tem tamanho máximo de 60 KB.

Esse filtro é automático e pode falhar em casos raros; por isso o Usuário vê o texto antes e pode **não enviar**.

## 7. Dados que não coletamos

O Desenvolvedor não acessa, coleta, armazena ou transmite:

- arquivos pessoais (documentos, fotos, vídeos, downloads ou pastas fora do diretório do Software);
- senhas, tokens de autenticação de terceiros, cookies ou dados de preenchimento automático;
- histórico de navegação, mensagens privadas, chat do jogo ou comunicações pessoais;
- coordenadas do jogador no mundo;
- lista completa de programas em execução;
- número de série de disco ou placa-mãe, endereço MAC ou identificadores derivados de hardware;
- dados bancários, CPF, RG ou outros documentos civis;
- dados pessoais sensíveis, como saúde, religião ou orientação sexual.

## 8. Armazenamento, segurança e compartilhamento

- Os dados são usados só para suporte técnico, correção de falhas e melhoria de compatibilidade.
- O Desenvolvedor não vende, aluga nem comercializa dados dos Usuários.
- Os relatórios chegam a um canal privado do serviço Discord, ao qual só o Desenvolvedor (e quem ele autorizar para suporte) tem acesso. O Desenvolvedor **apaga os relatórios manualmente em até [90] dias**; não existe apagamento automático.
- A transmissão usa HTTPS com verificação de certificado.
- O Discord (Discord Inc., Estados Unidos) atua como prestador de hospedagem do canal em nome do Desenvolvedor. Como os servidores ficam fora do Brasil, ocorre transferência internacional de dados, feita com base no art. 33 da LGPD. O Discord pode manter cópias conforme sua própria política, que o Desenvolvedor não controla.
- Em caso de incidente de segurança que possa causar risco aos Usuários, o Desenvolvedor comunicará os afetados e a ANPD.

## 9. Direitos do Usuário e controles

O Usuário pode, pelo e-mail [contato de privacidade]:

- confirmar se há dados seus e acessá-los (informando os 8 caracteres do ID da instalação que aparecem no relatório);
- pedir correção, anonimização ou exclusão dos relatórios ligados à sua instalação;
- pedir informação sobre com quem os dados foram compartilhados;
- se opor ao diagnóstico.

No Software, em [Configurações > Privacidade], o Usuário pode: desligar a **coleta extra** (o relatório fica mínimo: versão, sistema, memória e linhas de erro), desligar o **envio** de relatórios, e **apagar o ID** da instalação (gera outro aleatório e esquece o anterior).

Desinstalar o Software interrompe novas coletas, mas não apaga relatórios já enviados; para isso, use o contato acima. O Usuário também pode reclamar à Autoridade Nacional de Proteção de Dados (ANPD). Os pedidos são respondidos em até 15 dias.

## 10. Menores de idade

O Software pode ser usado por adolescentes. Menores de 12 anos só podem usar o Software com consentimento de um dos pais ou responsável, conforme o art. 14 da LGPD. Ao detectar que um relatório pertence a uma criança sem esse consentimento, o Desenvolvedor o apaga.

## 11. Limitação de responsabilidade

O Software é fornecido no estado em que se encontra. Nos limites permitidos pelo Código de Defesa do Consumidor, o Desenvolvedor não responde por danos causados por modificações feitas pelo próprio Usuário, por softwares de terceiros não autorizados ou por uso em desacordo com este EULA.

## 12. Alterações

Este EULA pode ser atualizado. Mudanças relevantes sobre dados serão avisadas no próprio Software antes de valerem, e o Software pedirá novo aceite quando a versão do termo mudar.

## 13. Lei aplicável e foro

Este EULA segue as leis brasileiras. Fica eleito o foro do domicílio do Usuário para resolver qualquer controvérsia.
