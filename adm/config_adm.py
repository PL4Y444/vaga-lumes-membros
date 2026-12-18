"""Configuracao PUBLICA do cliente ADM (gerada por empacotar-adm.py; aqui so valores de exemplo/teste).
So contem: URL do backend de login e CHAVES PUBLICAS. Nenhuma informacao do servidor de jogo."""
BACKEND_URL = "https://adm.EXEMPLO.com"
PERMITE_HTTP = False            # o empacotador so liga isto com --teste (http so em 127.0.0.1)
CHAVES_RESPOSTA = []            # Ed25519 publicas (hex) do backend (respostas assinadas)
CHAVES_PACOTE = []              # Ed25519 publicas (hex) de quem assina o pacote pos-login (chave de publicacao do dono)
BUILD = 1                       # numero da build; o backend recusa builds menores que a minima
VERSAO = "adm-1.0"
