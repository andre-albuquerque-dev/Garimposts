# Garimposts

Interface local e skill do Claude Code que assiste a vídeos curtos e lê carrosséis do Instagram por você. Cole o link de um Short, Reel, TikTok ou carrossel e ela transcreve o áudio, lê o que aparece na tela, confere as ferramentas citadas e devolve um texto organizado em português.

Feita para o vídeo que mostra uma skill ou um repositório na tela, mas não fala o nome nem coloca na descrição.

## Rodar (Windows)

Precisa de Windows 10 ou 11, [Git](https://git-scm.com/download/win), Python 3.13 e uma conta em uma das IAs abaixo.

1. Baixe o projeto e instale. O instalador põe o `ffmpeg`, se faltar, e as dependências em `.venv/`.

   ```powershell
   git clone https://github.com/andre-albuquerque-dev/Garimposts.git
   cd Garimposts
   powershell -ExecutionPolicy Bypass -File .\instalar.ps1
   ```

2. Abra `Abrir Garimposts.cmd`. A página fica em http://127.0.0.1:47615 enquanto a janela preta estiver aberta.
3. No topo, clique no botão da IA e conecte a sua conta.
4. Cole o link e clique em "Ler post".

O primeiro vídeo baixa o modelo de transcrição (cerca de 1,6 GB, uma vez só). Com GPU NVIDIA a transcrição usa a placa; sem ela, usa o processador. A leitura do texto da tela usa qualquer placa de vídeo com DirectX 12. Só foi testado em um computador com placa NVIDIA.

## Escolher a IA

| IA | Como conecta | O que gasta | Situação |
|---|---|---|---|
| Claude | [Claude Code](https://code.claude.com/docs/en/setup), com o login da sua conta | limite do seu plano | testado com conta real |
| ChatGPT | [Codex CLI](https://learn.chatgpt.com/docs/auth): `npm install -g @openai/codex` | limite do seu plano | testado só com respostas simuladas |
| Grok | [Grok Build](https://docs.grok.com/build/overview): `npm install -g @xai-official/grok` | limite da sua conta; confira as regras do plano | testado só com respostas simuladas |
| Gemini | chave do [Google AI Studio](https://aistudio.google.com/apikey), colada na página | cota da chave | testado só com respostas simuladas |

Em Claude, ChatGPT e Grok, o login acontece no programa oficial: o Garimposts não vê a senha. A chave do Gemini fica cifrada pelo Windows em `~/.ledor-reels` e nunca volta para a página. Os comandos com `npm` precisam do [Node.js](https://nodejs.org).

O Gemini usa chave porque o Gemini CLI [deixou de aceitar contas pessoais](https://geminicli.com/docs/resources/quota-and-pricing/). No nível gratuito, o Google [pode usar o que você envia](https://aistudio.google.com/docs/pricing) para melhorar os produtos dele. **Se o projeto da chave tiver faturamento ativo, a leitura pode ser cobrada.**

## Consumo de tokens

Baixar, transcrever e ler o texto da tela acontece no seu computador e não gasta tokens. Gastam tokens a leitura do post e, só se você clicar, a criação do prompt. A página mostra o gasto de cada leitura logo abaixo do resultado.

**Claude, medido em 30/12/2026 (uma leitura de cada post):**

| Post | Leitura: entrada | Leitura: saída | Gerar prompt: entrada | Gerar prompt: saída |
|---|---|---|---|---|
| Carrossel com 11 fotos | 24.718 | 2.684 | 4.176 | 1.312 |
| Short com fala, 18 quadros | 36.766 | 1.649 | 4.404 | 1.451 |
| TikTok cheio de texto, 18 quadros | 41.100 | 3.728 | 5.730 | 1.485 |

A entrada inclui a parte reaproveitada do cache. O TikTok fez dois pedidos: o segundo confere nomes duvidosos em imagem ampliada.

**Outras IAs: não medido.** O texto enviado é praticamente o mesmo; a maior diferença está em como cada uma conta as imagens. São no máximo 18 por leitura, mais até 24 recortes pequenos quando há nome duvidoso.

| IA | Tokens por imagem | Só as imagens de um vídeo com 18 quadros |
|---|---|---|
| ChatGPT | [blocos de 32×32 px × 1,2](https://developers.openai.com/api/docs/guides/images-vision): cerca de 1.100 em 720×1280 | cerca de 20 mil (estimativa) |
| Gemini | [1.120 no padrão do Gemini 3](https://aistudio.google.com/docs/media-resolution) | cerca de 20 mil (estimativa) |
| Grok | não publicado nas páginas consultadas | sem estimativa |

Some a isso o texto do post e as instruções do programa de cada IA. O Grok Build ainda faz um pedido pequeno a mais, para dar título à sessão. Quanto isso representa do limite varia com o plano e o modelo.

## Usar

**Interface:** abra `Abrir Garimposts.cmd` e cole o link. O post vira um texto único, dividido como o original, com cada item ligado à foto em que aparece. Marque o que interessa e use "Copiar para o Claude": o texto já vai com o pedido para ele criar um prompt para o seu projeto. No fim do texto, "Gerar prompt para o Claude" interpreta o resultado e a transcrição e escreve o prompt por você: post de skills vira um pedido para criar uma pasta e aplicar as skills nela; post que ensina, um pedido para fazer; post informativo ou comercial, uma avaliação do que dá para criar. O prompt fica guardado com o post. Repetir um dos dois últimos links abre na hora.

**Claude Code**, na pasta do projeto (com `.\instalar.ps1 -Global`, em qualquer pasta). Este caminho usa sempre o Claude:

```
/ledor-reels https://www.youtube.com/shorts/...
```

Só ficam guardados o post atual e o anterior: notas em `biblioteca/`, vídeos e quadros em `trabalho/`. A cada post novo, os mais antigos são apagados em definitivo, nos dois caminhos. Copie o que quiser manter.

## O que ele aceita

| Rede | Aceita | Limite |
|---|---|---|
| YouTube | só Shorts | 3 minutos |
| Instagram | Reels, fotos e carrosséis | 10 minutos de vídeo por post |
| TikTok | vídeos (posts de fotos, não) | 10 minutos |

A música de fundo de posts do Instagram só com fotos não é transcrita.

## Contas do Instagram e do TikTok

A maioria dos posts abre sem login. Para os outros, clique no ícone do Instagram ou do TikTok, no topo; o conectado ganha um ✓. Há dois jeitos:

- **Usar a conta já aberta no Chrome:** instale uma vez a extensão da pasta `extensao/`. Em `chrome://extensions`, ligue o "Modo do desenvolvedor", clique em "Carregar sem compactação" e escolha a pasta. Use o perfil do Chrome em que a sua conta está aberta. O Garimposts abre sozinho; clique em "Usar a conta deste navegador". A extensão só envia a sessão quando você clica, e só para o Garimposts. O Chrome não deixa outro programa ler a conta aberta, por isso ela é necessária.
- **Entrar em outra janela:** a página oficial abre separada e você entra por lá.

O Garimposts não vê sua senha. Ele guarda só a sessão, cifrada pelo Windows, em `~/.ledor-reels`, e "Desconectar" apaga o arquivo. A conta só é usada quando o post exige login ou quando a versão pública vem em baixa resolução.

O Instagram e o TikTok podem limitar contas usadas por ferramentas automáticas. Prefira uma conta secundária.

## Proteções

- Duração e formato são conferidos antes do download; o tamanho, durante.
- Só abre endereços oficiais das três redes. O arquivo baixado precisa ser mesmo vídeo ou imagem, e toda imagem é regravada.
- Legenda, fala e texto da tela são tratados como dados. Na interface, a IA que lê o post fica sem ferramentas e sem acesso à sua sessão do Instagram ou do TikTok.
- A extensão só lê cookies do Instagram e do TikTok, e cada envio usa um código que vale uma vez, por 5 minutos. Ela não protege contra um programa malicioso já instalado no seu computador.
- A página só responde neste computador, recusa pedidos de outros sites e não interpreta código vindo dos posts.

Isso reduz o risco, mas nenhuma proteção é total. Pela skill, o Claude Code continua com as permissões da sua sessão: não aprove comandos que você não entende.

## Testes

```powershell
.\.venv\Scripts\python.exe -m unittest discover tests
```

## Contribuir

A `main` é protegida: toda mudança entra por pull request, com aprovação do dono do repositório. Não envie cookies, chaves nem as pastas `trabalho/` e `biblioteca/`; elas já estão no `.gitignore`.

O motor de quadros e transcrição é o [claude-real-video](https://github.com/HUANGCHIHHUNGLeo/claude-real-video) (MIT).
