# Fonte unica (Vaga-Lumes)
| Componente | FONTE (editar so aqui) | Copias GERADAS (nunca editar) |
|---|---|---|
| Launcher do jogo | ~/vaga-lumes (ui/index.html, main.py, launcher/) | ~/vaga-lumes-membros (publicar.py faz rsync), janela.html (gerado por main.py), /tmp/vl-publicado-* |
| Launcher ADM | ~/vaga-lumes/adm + main_adm.py | ~/vaga-lumes-adm-dist (empacotar-adm.py), ~/.local/share/vaga-lumes-adm |
| Painel ADM do servidor | ~/vagalume-adm | - |
| Core / habilidades | ~/vagalumes-core, ~/vagalumes-habilidades-cliente | jars em mods/ (vl publicar) |
| Ferramentas | ~/vaga-lumes-ferramentas, ~/ferramentas/vl | - |

Causa das regressoes: varias copias (membros, adm-dist, backups, janela.html) e `rsync --delete`/publicar copiando uma
fonte velha por cima do que estava no ar, sem nenhum teste de que as correcoes continuavam la.

Trava (guarda.py, roda sozinha no publicar.py e em `vl publicar`/`vl coregen`):
1. Historico git LOCAL (sem remoto) em ~/.vl-historico/<fonte>.git, commit antes e depois de publicar. Comparar/restaurar:
   `vl guarda historico vaga-lumes`; `git --git-dir=~/.vl-historico/vaga-lumes.git diff <hash> -- ui/index.html`;
   restaurar: `... --work-tree=~/vaga-lumes checkout <hash> -- ui/index.html`.
2. Anti-sobrescrita: fonte mais velha (data+conteudo) que o publicado = publicar aborta e mostra o diff. `--forcar` ignora.
3. Marcadores de correcoes (CORRECOES.json, lista em CORRECOES.md) + teste visual headless (Chrome, 4 tamanhos: JOGAR/tela
   dentro da janela, sem overflow, noticias com rolagem). `vl verificar` ou `vl launcher-teste`. Falhou = nao publica.
4. Painel ADM: cartao VERIFICACAO (verde/vermelho) le ~/.vl-ultimo-verificar.json.
Ao corrigir algo importante: adicione o marcador em CORRECOES.json.
