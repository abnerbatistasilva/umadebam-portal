# Tesouraria do grupo de jovens

## Rodar no Mac

Abra esta pasta no VS Code. No terminal integrado, execute:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python app.py
```

Abra http://127.0.0.1:8000 e importe o seu arquivo TESOURARIA.xlsx. O ZIP contém o código do painel. A planilha fica com você.

## Dados exibidos

A importação lê os valores salvos na aba Planilha1. As fórmulas que dependem de outras abas são calculadas pelo Excel. Após editar a planilha, recalcule e salve no Excel antes de importar.

Os blocos com nomes dos meses na segunda linha alimentam o saldo e o histórico. O balancete e o saldo vêm dos valores publicados no Excel. A Conferência aparece em um resumo próprio com detalhamento das movimentações, pois seus valores já integram agosto. As descrições e datas das movimentações seguem a apresentação da aba.

Cada importação válida substitui o relatório anterior. Envie sempre o histórico completo. Este importador espera o layout atual da planilha, com um bloco por mês em um único ano. O painel roda localmente. Logins, sincronização e consulta offline em celulares permanecem pendentes.

## Portal UMADEBAM

Copie os arquivos do pacote para a pasta do projeto atual ou abra a pasta deste pacote no VS Code. Para reaproveitar a Tesouraria em uma pasta nova, copie seu tesouraria.sqlite3 para ela com o servidor parado.

Depois de ativar o ambiente virtual e instalar as dependências, crie suas contas:

```bash
python -m flask --app app criar-usuario abner admin
python -m flask --app app criar-usuario coordenador-geral geral
python -m flask --app app criar-usuario coordenador-regional regional
python app.py
```

As contas são individuais. Admin importa planilhas e consulta ambas as áreas. Geral consulta ambas. Regional consulta apenas o Retiro. Admin e geral somam até quatro contas. O filtro por região ajuda na consulta, e o perfil regional pode consultar a lista completa do Retiro.

Entre em http://127.0.0.1:8000 e, em Retiro, importe o arquivo ACAMPS2K27.xlsx. As quantidades em Totais da planilha são os valores salvos das tabelas 3, 4, 5 e 7. Recalcule e salve o Excel antes de importar. A pesquisa de inscritos não altera os totais do Excel.

O portal está preparado para testes locais. A publicação exige HTTPS, armazenamento persistente para o banco e proteção contra tentativas repetidas de login na hospedagem. Configure PORTAL_HTTPS=1 quando o serviço estiver atrás de HTTPS.
