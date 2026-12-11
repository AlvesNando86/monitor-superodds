# Alerta Super Odds Cloud — ponte de alertas

## O que este projeto faz
- Recebe eventos enviados por uma **API/feed autorizado** via webhook.
- Filtra odds por faixa.
- Evita duplicatas durante um período configurável.
- Registra histórico em SQLite.
- Envia alertas ao Telegram privado e/ou grupo.
- Expõe painel web em `/` e status em `/health`.

## Limitação essencial
Este projeto **não coleta odds diretamente** de 99Play, Betarobet, BR365, OddsTurbo, Finta ou Velvetspin. Algumas plataformas proíbem coleta automatizada/uso de robôs nos termos. O sistema só deve receber dados de APIs oficiais, feeds licenciados ou integrações cuja utilização tenha sido autorizada pela respectiva operadora. Não use endpoints privados, cookies de sessão, credenciais da conta ou mecanismos para contornar proteções.

## Implantação sugerida
1. Crie um repositório privado no GitHub e envie os arquivos deste pacote.
2. No Render, crie um Web Service a partir do repositório usando o `render.yaml`.
3. Configure `TELEGRAM_BOT_TOKEN` com o token do seu bot e `TELEGRAM_CHAT_IDS` com seu chat privado e/ou grupo.
4. O `WEBHOOK_SECRET` será gerado pelo Render. Guarde-o em local seguro.
5. Após publicar, abra `/` para o painel e `/health` para verificar o serviço.
6. Configure cada provedor autorizado para enviar POST ao endereço:
   `https://SEU-SERVICO.onrender.com/webhook/NOME-DA-CASA`
   com cabeçalho `Authorization: Bearer SEU_WEBHOOK_SECRET`.

## Formato do evento recebido
```json
{
  "event": "Time A x Time B — mercado X",
  "odd": 1.85,
  "url": "https://endereco-publico-do-evento"
}
```
O campo `url` é opcional e atualmente não é incluído na mensagem do Telegram.

Nomes aceitos para `{NOME-DA-CASA}`: `99play`, `betarobet`, `br365`, `oddsturbo`, `finta`, `velvetspin`.

## Teste manual
Com o serviço publicado, envie um POST para `/webhook/99play` com:
- `Authorization: Bearer SEU_WEBHOOK_SECRET`
- `Content-Type: application/json`
- corpo JSON do exemplo acima.

Para testar apenas o Telegram, use POST `/api/test-telegram` com o mesmo cabeçalho.

## Segurança
- Nunca compartilhe o token do Telegram ou o segredo do webhook.
- Não coloque segredos em repositórios públicos.
- Use chat IDs específicos e revogue/regenere o token se houver suspeita de exposição.
- O painel é uma visão operacional básica; antes de uso público, proteja-o com autenticação e HTTPS (o Render fornece HTTPS).
