# FaceSwap — Colagem de Rosto

Aplicativo para Windows que oferece uma interface gráfica para executar o workflow **Face Swap Colagem Rosto v15** no [ComfyUI](https://github.com/comfyanonymous/ComfyUI).

O projeto reúne seleção de fotos de referência, máscara retangular manual, processamento individual ou em lote, pré-visualização e opções de redimensionamento e upscale.

> **Importante:** este repositório contém o código-fonte e o workflow. Os modelos de IA e os custom nodes do ComfyUI não são distribuídos aqui e precisam ser instalados separadamente. Os resultados dependem dos modelos, versões e recursos de hardware disponíveis.

## Estrutura

```text
FaceSwap-Colagem-de-Rosto/
├── main.py
├── workflow_converter.py
├── Face Swap Colagem Rosto v15.json
├── app.png
├── requirements.txt
├── .gitignore
├── README.md
└── CONTRIBUTING.md
```

## Requisitos

- Windows 10 ou 11.
- Python 3.10 ou superior para executar a interface.
- ComfyUI instalado e configurado localmente.
- Modelos e custom nodes exigidos pelo workflow.
- GPU e memória compatíveis com os modelos escolhidos.

## Instalação

1. Clone o repositório:
   ```bash
   git clone https://github.com/leandroupdate/FaceSwap-Colagem-de-Rosto.git
   cd FaceSwap-Colagem-de-Rosto
   ```
2. Crie e ative um ambiente virtual:
   ```powershell
   py -m venv .venv
   .venv\Scripts\Activate.ps1
   ```
3. Instale as dependências da interface:
   ```bash
   python -m pip install --upgrade pip
   pip install -r requirements.txt
   ```
4. Configure o caminho do ComfyUI. O aplicativo aceita:
   - `COMFYUI_DIR`: pasta principal do ComfyUI.
   - `COMFYUI_PYTHON`: caminho do Python da instalação do ComfyUI, usado para iniciar o servidor e converter imagens HEIC.

   Sem essas variáveis, o aplicativo utiliza `E:\ComfyUI\ComfyUI` e procura o Python embutido em `..\python_embeded\python.exe`.
5. Para importar imagens HEIC/HEIF, instale `pillow-heif` no ambiente Python usado pelo ComfyUI.
6. Instale os modelos e custom nodes listados abaixo.
7. Execute:
   ```bash
   python main.py
   ```

## Modelos e custom nodes

O workflow v15 espera uma instalação do ComfyUI com os componentes abaixo. Os nomes e locais dos arquivos devem corresponder aos configurados no workflow.

### Modelos

- FLUX.2 Klein 4B
- Qwen 3 4B
- FLUX.2 VAE
- SAM3
- 2x Lexica RRDBNet Sharp
- `bfs_head_v1_flux-klein_4b.safetensors` (referenciado nas notas do workflow)

### Custom nodes

- RulZ Nodes (`comfyui-rulznodes`)
- WAS Node Suite
- Easy SAM3
- NaturalFaceRestore
- GGUF
- rgthree

A lista descreve dependências esperadas, não inclui os modelos nem pacotes de terceiros. Consulte a documentação de cada projeto para instalação e licenças.

## Como usar

1. Inicie o ComfyUI ou deixe o aplicativo iniciá-lo em segundo plano.
2. Abra o FaceSwap.
3. Escolha a foto de referência.
4. Se desejar, marque a região da cabeça com a ferramenta de máscara retangular.
5. Adicione fotos de origem ou selecione uma pasta para processamento em lote.
6. Ajuste prompt, redimensionamento total, redimensionamento do rosto e opções de recorte, reintegração e upscale.
7. Clique em **PROCESSAR**.
8. Confira os resultados na pré-visualização e na pasta de saída.

O servidor local é acessado em `http://127.0.0.1:8188`. O processamento ocorre na instalação local do ComfyUI.

## Configuração do ComfyUI

Exemplo no PowerShell:

```powershell
$env:COMFYUI_DIR = "D:\IA\ComfyUI"
$env:COMFYUI_PYTHON = "D:\IA\ComfyUI\python_embeded\python.exe"
python main.py
```

## Compilação para Windows

O executável e a pasta de bibliotecas internas não foram incluídos. A compilação deve ser validada pelos colaboradores após conferir dependências e caminhos da instalação local. Teste qualquer build em uma instalação limpa do ComfyUI e documente as ferramentas e versões utilizadas.

## Privacidade e uso responsável

Use somente imagens que você tenha autorização para processar. Respeite a privacidade, os direitos de imagem e as regras aplicáveis. Não use o aplicativo para enganar, assediar ou se passar por outra pessoa.

## Colaboração

Leia [CONTRIBUTING.md](CONTRIBUTING.md) para relatar problemas e propor melhorias.

## Créditos

Criado por [leandro.update](https://www.instagram.com/leandro.update/).

---

**Licença:** ainda não definida. Até que uma licença seja adicionada pelo mantenedor, não presuma que o código possa ser redistribuído ou utilizado sob uma licença permissiva.
