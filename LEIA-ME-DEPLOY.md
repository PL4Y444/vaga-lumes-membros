# Launcher ADM com login — LEIA-ME de deploy (passos simples)

## Como funciona (resumo)
- O cliente ADM tem **só**: telinha de login embutida, a URL do backend (https) e CHAVES PÚBLICAS. Não tem endereço do servidor de jogo, URLs de manifesto, `ui/index.html`, assets, usuário ou senha.
- Uma tela única: aviso curto + Usuário + Senha + caixa de consentimento + **Entrar** (e Sair). Campo de código 2FA só aparece se a conta tiver 2FA.
- O backend (Python, **Argon2id** + SQLite, neste PC, só em 127.0.0.1) confere a senha (pepper secreto, hash falso para usuário inexistente, tempo constante), aplica bloqueio progressivo (5 erros em 10 min → 15 min, dobrando; por usuário e por IP) e registra tudo (inclusive inexistentes e bloqueadas).
- Login certo → o backend devolve um **pacote assinado** (Ed25519, chave de publicação do dono) com o launcher completo + UI + endereço do servidor. O cliente confere a assinatura e carrega **em memória** (módulos Python por importador próprio; UI por servidor local 127.0.0.1 de caminho aleatório lendo da memória). O endereço do servidor nunca é gravado em disco pelo launcher (o `save_config` é filtrado).
- Toda resposta do backend é assinada (Ed25519) e o cliente confere com a chave pública embutida. Erro de credencial mostra só "Usuário ou senha inválidos"; rede/assinatura/versão antiga/dispositivo bloqueado mostram "Não foi possível iniciar." e fecham.
- Sessão: token aleatório de 256 bits (só o hash fica no banco), vive 3 min sem heartbeat (o launcher manda 1/min), teto de 12 h. Revogou → o launcher fecha em até 1 min.

## Ordem de aplicação dos patches
```
cd ~/vaga-lumes && bash ~/vaga-lumes-seg/aplicar-seg.sh      # seg.patch primeiro (já deve estar feito)
cd ~/vaga-lumes && patch -p1 -E < ~/vaga-lumes-adm/adm.patch              # cria adm/, backend/, main_adm.py, LEIA-ME-DEPLOY.md
cd ~/vaga-lumes-ferramentas && patch -p1 -E < ~/vaga-lumes-adm/adm-ferramentas.patch   # cria adm-admin.py e empacotar-adm.py
```
O adm.patch só **cria** arquivos novos (nenhum arquivo existente é alterado), então não conflita com a otimização. Nada disso entra no `publicar.py` (lista APP explícita): o cliente ADM **não vai** para GitHub.

## 1) Preparar (uma vez)
```
python3 -m venv ~/.vaga-lumes-adm-venv && ~/.vaga-lumes-adm-venv/bin/pip install -r ~/vaga-lumes/backend/requirements.txt
alias adm-admin='~/.vaga-lumes-adm-venv/bin/python ~/vaga-lumes-ferramentas/adm-admin.py'
adm-admin iniciar        # cria ~/.vaga-lumes-chaves/adm-resp.pem (assina respostas) e adm-pepper.bin (pepper). Ambos 600.
```
Faça cópia OFFLINE dos dois arquivos (sem o pepper, nenhuma senha vale mais). A chave de publicação `vagalumes-ed25519.pem` já existe.

## 2) Rodar o backend (só 127.0.0.1)
Crie `~/.config/systemd/user/vagalumes-adm.service`:
```
[Unit]
Description=Backend login Vaga-Lumes ADM
[Service]
ExecStart=%h/.vaga-lumes-adm-venv/bin/python %h/vaga-lumes/backend/server.py 8787
Restart=always
[Install]
WantedBy=default.target
```
`systemctl --user daemon-reload && systemctl --user enable --now vagalumes-adm`. Não abra porta no firewall: ele escuta só em loopback.

## 3) TLS pela internet: Cloudflare Tunnel
**Recomendado (túnel nomeado, URL fixa; precisa de um domínio no Cloudflare, ~US$10/ano):**
```
cloudflared tunnel login
cloudflared tunnel create vagalumes-adm
cloudflared tunnel route dns vagalumes-adm adm.SEUDOMINIO.com
# ~/.cloudflared/config.yml:  tunnel: vagalumes-adm / credentials-file: ... / ingress: - hostname: adm.SEUDOMINIO.com  service: http://127.0.0.1:8787 / - service: http_status:404
cloudflared tunnel run vagalumes-adm      # (instale como serviço: cloudflared service install)
```
Prós: HTTPS pronto, sem abrir porta, URL fixa (vai embutida no cliente). Contras: precisa do domínio e do PC ligado (PC off = ninguém loga; isso é "fail closed").
**Sem domínio (túnel rápido `cloudflared tunnel --url http://127.0.0.1:8787`):** grátis, mas a URL muda a cada reinício, então o cliente (que tem a URL embutida) quebraria toda vez; só serve para teste.
Alternativa **não implementada**: Cloudflare Worker com Argon2id em WASM exige plano pago (CPU maior); o Worker gratuito não aguenta Argon2id.

## 4) Criar usuário e publicar o pacote
```
adm-admin criar fulano            # senha forte gerada (mostrada UMA vez); --digitar para digitar sem eco; --totp liga 2FA (mostra segredo + QR no terminal)
adm-admin listar | status | log -n 50
python3 ~/vaga-lumes-ferramentas/empacotar-adm.py --backend-url https://adm.SEUDOMINIO.com --build 1   # use o python do venv (precisa de cryptography)
adm-admin publicar-pacote ~/vaga-lumes-adm-pacote-1.json
```
O cliente fica em `~/vaga-lumes-adm-dist/` (fora do git, sem dado do servidor; o empacotador aborta se achar). Entregue a pasta (zip) a cada admin **em privado**; ele precisa de Python + `pip install pywebview` (ou gere o .exe abaixo).
Sempre que mudar o launcher: rode `empacotar-adm.py` com `--build` igual e `publicar-pacote` de novo; quem está logado pega no próximo login (a série só sobe; o cliente recusa pacote mais velho).

## 5) .exe do Windows (NÃO TESTADO)
Numa máquina Windows com Python: `pip install pywebview pyinstaller` e na pasta do dist: `pyinstaller --onefile --noconsole --name Vaga-Lumes-ADM main_adm.py` (o `adm/_deps.py` gerado leva a stdlib que o launcher carregado usa). O .exe NÃO sobe em release do GitHub: entregue direto. Se quiser pelo workflow `exe.yml`, adapte-o para usar `~/vaga-lumes-adm-dist` em repositório privado (nunca no público `vaga-lumes-membros`).

## 6) Revogar
```
adm-admin revogar-conta fulano        # derruba sessões; launcher fecha em ≤1 min
adm-admin revogar-sessao todas        # ou usuário / prefixo
adm-admin trocar-senha fulano --gerar
adm-admin build-minima 2              # builds menores deixam de logar e fecham no próximo pulso
adm-admin builds-ok <sha256...>       # (opcional) só builds com esse hash de integridade
adm-admin bloquear-hwid <hash>        # dispositivo (hash visto no log)
adm-admin desbloquear <usuario|IP>    # tira bloqueio por tentativas
```
**Build antiga do ex-dev:** não tem usuário/senha nem a URL/chaves do backend novo; o backend nunca entrega nada sem login, e `build-minima` acima a derruba mesmo se alguém lhe der uma conta. Também rotacione o que está em `backups/seguranca-1218/AUDITORIA.md` (webhook do Discord, token do gh, release público "adm" etc.).

## Testes rápidos (existem e rodam em < 1 s)
`cd ~/vaga-lumes/backend && ~/.vaga-lumes-adm-venv/bin/python -m unittest teste_backend` e `python3 -m py_compile` nos .py.

## Limites honestos
- O cliente roda na máquina do admin: um admin malicioso pode extrair da memória o que já recebeu (pacote/endereço). As permissões reais (login, sessão, versão mínima) ficam no servidor; ações administrativas futuras devem ser requisições autenticadas ao backend.
- Consentimento: só enviamos o que a tela mostra (hash do ID do SO, versão/sha da build, SO/arquitetura, hora) + usuário/senha. HWID é sinal de auditoria, não barreira. Não coletamos logs do PC do admin; "logs" = eventos de segurança registrados no backend.
- Revogação vale em ≤1 min (heartbeat). Backend no PC do dono = PC desligado/túnel caído = ninguém entra.
- Resposta "pede código 2FA" só aparece depois de acertar a senha (para contas com 2FA); contas sem 2FA nunca pedem.
- Cloudflare vê o tráfego do túnel (termina o TLS). Se isso for problema, use VPS própria com Caddy/Let's Encrypt.
- NÃO verificado: janela real (pywebview) ponta a ponta, Windows real (por ordem do dono, nada foi feito no pcwin), .exe, túnel Cloudflare, qr/otpauth em app real. Verificado: py_compile, 12 testes do backend, importação em memória do launcher a partir do pacote, assinatura/adulteração do pacote, geração do cliente sem dados do servidor.

## Ver a tela de login sem deploy (demo local, só no staging ~/vaga-lumes-adm)
`~/vaga-lumes-adm/demo-login.sh` sobe o backend em 127.0.0.1 com banco/chaves temporários em /tmp, cria o usuário `demo` com senha aleatória (aparece no terminal), 2FA desligado, e abre a janela real do launcher ADM (800x612, fixa). Ao fechar, apaga o temporário. Sem janela: `preview/login.html` (stub) e `preview/prints.sh` (capturas). A tela é gerada por `ferramentas-adm/gerar-tela.py` (modelo + fontes/cenário em base64); `adm/tela.py` não se edita à mão.

## 7) O que ficou rodando NESTE PC (deploy 18/12)
- `vagalumes-adm.service` (systemd --user): backend em 127.0.0.1:8787, reinicia sozinho; banco em `~/.vaga-lumes-adm-dados` (700), segredos em `~/.vaga-lumes-chaves` (600). `loginctl enable-linger` ligado: sobe no boot mesmo sem login.
- `vagalumes-adm-tunel.service`: `cloudflared` quick tunnel (sem conta) + `~/vaga-lumes-ferramentas/adm-tunel.py`, que espera o túnel registrar e o DNS resolver e então publica `adm-endpoint.json` (URL atual assinada com a chave de respostas do backend, Ed25519) no repo público `vaga-lumes-membros` (só URL + assinatura).
- Status/logs: `systemctl --user status vagalumes-adm vagalumes-adm-tunel`, `journalctl --user -u vagalumes-adm-tunel -f`, `adm-admin status|log -n 50|listar`. URL atual: `cat ~/.vaga-lumes-adm-dados/tunel-url.txt`.
- Contas: `adm-admin criar NOME --digitar` (senha min. 12, sem eco) ou sem a flag para gerar. Trocar senha: `adm-admin trocar-senha NOME [--gerar]`. Revogar: ver seção 6.
- Descoberta: o cliente lê o `adm-endpoint.json` (confere a assinatura com a chave pública embutida) e usa a URL do arquivo; se falhar, usa a URL embutida (fallback). Empacotar com `--descoberta https://raw.githubusercontent.com/PL4Y444/vaga-lumes-membros/main/adm-endpoint.json`.
- LIMITAÇÃO do endereço temporário: toda vez que o túnel reinicia (reboot, queda longa), a URL muda; o DNS novo leva ~3-5 min e o cache do raw.githubusercontent até ~5 min. Nesse intervalo o login falha ("Não foi possível iniciar"); a URL embutida no cliente só vale até o primeiro reinício. Solução definitiva: túnel nomeado com domínio (seção 3). Ver `journalctl` se o login não voltar em ~10 min.
- O cliente pronto fica em `~/vaga-lumes-adm-dist` (não publicar release; entregar em privado, ex.: zip por mensagem direta). Requer Python + `pip install pywebview`.
