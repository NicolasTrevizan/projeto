# Site para salão de beleza

O projeto está separado por função: banco de dados, regras de agendamento, servidor e arquivos da página. Para iniciar, continua bastando executar **um arquivo Python**.

## Como abrir o site

1. Instale Python 3.12 ou superior e marque **Add Python to PATH** durante a instalação.
2. Abra esta pasta no VS Code e selecione **Terminal → Novo Terminal**.
3. Execute:

   ```powershell
   python salao.py
   ```"

   Se o comando `python` não funcionar, tente `py salao.py`.
4. O site abrirá no navegador. Se isso não acontecer, acesse <http://127.0.0.1:8000/>.
5. Para fechar o site, volte ao terminal e pressione **Ctrl+C**.

Não precisa instalar bibliotecas extras: o programa usa Python e SQLite, incluídos na instalação normal do Python.

## Acesso administrativo

Para entrar na área administrativa local:

- **Usuário/e-mail:** `admin`
- **Senha:** `admin`

A página **Cadastros** e a página **Editar** exigem uma conta administrativa. Para criar a primeira conta, pare o servidor, abra o terminal nesta pasta e execute:

```powershell
python salao.py criar-admin
```

Digite o nome, o e-mail e uma senha com pelo menos 12 caracteres. A senha é solicitada sem aparecer no terminal e fica guardada como hash no banco. Depois, inicie normalmente com `python salao.py` e entre quando abrir Cadastros ou Editar. A criação de contas administrativas não fica disponível no site.

## Pastas e arquivos

```text
projeto/
├── salao.py                 Inicia o banco, o servidor e abre o navegador
├── banco.py                 Tabelas SQLite, categorias iniciais e consultas
├── agendamentos.py          Valida e grava as reservas
├── autenticacao.py          Cadastro, login e sessões de clientes e admins
├── cadastros.py             Salva cadastros, avaliações, localização e fotos
├── site_salao.py            Endereços do site e respostas às requisições
├── templates/
│   ├── inicio.html          Página principal com especialistas e localização
│   ├── cadastro.html        Formulário para cadastrar especialistas e localização
│   ├── entrar.html          Formulário de login de clientes
│   ├── cadastro-cliente.html Formulário para criar conta de cliente
│   ├── entrar-admin.html    Login administrativo
│   └── editar.html          Formulário para editar especialistas cadastrados
├── static/
│   ├── css/
│   │   └── estilo.css       Cores, aparência e layout responsivo
│   ├── js/
│   │   ├── servicos.js      Mostra serviços gradualmente nos formulários
│   │   ├── galeria.js       Alterna as fotos dos especialistas
│   │   └── confirmar-exclusao.js Confirma remoções na aba Editar
│   └── imagens/
│       └── foto-ilustrativa.svg Imagem de perfil ilustrativa
│           enviadas/        Fotos adicionadas pelo formulário
└── dados/
    └── salao.db             Banco criado automaticamente ao iniciar
```

- **`salao.py`** é o único arquivo que você inicia.
- **`banco.py`** cria as tabelas para categorias, profissionais, serviços, horários, agendamentos, contas de clientes e sessões de login. Na primeira execução, cadastra apenas as categorias e horários; especialistas e serviços ficam vazios para você adicionar pela aba Cadastros.
- **`agendamentos.py`** valida os dados do formulário, confere o horário de funcionamento e evita reservas sobrepostas para o mesmo profissional.
- **`autenticacao.py`** cadastra clientes e administradores, verifica senhas armazenadas com hash e valida sessões com expiração de sete dias.
- **`cadastros.py`** permite salvar uma nota de 1 a 5 estrelas, endereço, link de mapa e cadastrar especialistas com até cinco serviços, preços e fotos por profissional. Fotos enviadas ficam em `static/imagens/enviadas/`.
- **`site_salao.py`** conecta a página ao banco e trata o formulário enviado pelo cliente.
- **`templates/inicio.html`** mostra especialistas, serviços, avaliações e localização.
- **`templates/entrar.html`** permite ao cliente entrar com e-mail e senha.
- **`templates/cadastro-cliente.html`** permite criar uma conta de cliente com nome, e-mail, telefone e senha.
- **`templates/entrar-admin.html`** permite que somente administradores autorizados entrem na área de Cadastros e Edição.
- **`templates/cadastro.html`** contém a aba Cadastros, para adicionar especialistas, serviços e editar a localização. Permite selecionar até cinco fotos de uma vez; o próximo campo de serviço aparece quando o nome e o preço anteriores forem preenchidos.
- **`templates/editar.html`** contém a aba para atualizar especialistas, trocar ou excluir fotos individualmente, adicionar fotos à galeria e excluir serviços ou especialistas. Especialistas excluídos ficam ocultos e os registros são preservados para manter o histórico de agendamentos; serviços com reservas antigas também são mantidos no banco, mas deixam de ser oferecidos quando removidos do cadastro.
- **`static/js/servicos.js`** controla a exibição gradual de até cinco serviços e preços no cadastro e na edição.
- **`static/js/galeria.js`** alterna automaticamente entre as fotos a cada quatro segundos, oferece botões para avançar/voltar e pausa enquanto o carrossel está em foco ou sob o ponteiro. Respeita a preferência do navegador por movimento reduzido.
- **`static/js/confirmar-exclusao.js`** pede confirmação antes de excluir uma foto, serviço ou especialista.
- **`static/css/estilo.css`** cuida das cores, dos tamanhos e da adaptação para celular.
- **`dados/salao.db`** guarda os dados. É criado automaticamente; não o apague se quiser manter os agendamentos.

Clientes precisam entrar ou criar uma conta para realizar um agendamento. A conta é iniciada automaticamente após o cadastro; o agendamento usa os dados salvos na conta. A administração é separada e exige uma conta criada pelo terminal.

Este projeto utiliza um servidor HTTP embutido destinado ao uso local. Antes de disponibilizá-lo na internet, será necessário escolher uma hospedagem, configurar HTTPS e um servidor de aplicação apropriado, revisar proteções contra CSRF e tentativas repetidas de login, configurar backup do banco e decidir como serão enviadas as confirmações. Não use dados reais de clientes nem exponha o servidor atual diretamente à internet.

Quando a aplicação estiver atrás de HTTPS na hospedagem, configure a variável de ambiente `SALAO_COOKIE_SECURE=1` para que os cookies de sessão só sejam enviados por conexões seguras.

Na primeira execução, a página principal não vem preenchida com especialistas nem serviços fictícios. Abra a aba **Cadastros** para cadastrar cada especialista, adicionar imagens, até cinco serviços com seus preços e configurar o endereço do estabelecimento. Depois, as estrelas na página principal permitem registrar uma nota de 1 a 5 para cada especialista.
