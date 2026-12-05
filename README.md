# Face Swap - Colagem de Rosto

Aplicativo para executar o workflow **Face Swap Colagem Rosto v15** usando uma instalação local do ComfyUI.

## Baixar o aplicativo pronto (Windows)

Se você só quer usar o programa, baixe **Face Swap Colagem de Rosto.exe** na página [Releases](https://github.com/leandroupdate/FaceSwap-Colagem-de-Rosto/releases/latest). Esta é a versão independente: não precisa da pasta `_internal`.

O aplicativo ainda precisa de uma instalação local do ComfyUI, dos modelos e dos nós personalizados descritos abaixo.

## Executar pelo código-fonte

Para desenvolver ou executar pelo Python, use os arquivos deste repositório. Não é necessário usar a pasta `_internal` do empacotamento do executável.

1. Instale o Python para Windows.
2. Clone ou baixe este repositório.
3. Abra o terminal na pasta do projeto.
4. Instale as dependências:

   ```powershell
   python -m pip install -r requirements.txt
   ```

5. Execute:

   ```powershell
   python main.py
   ```

Os arquivos `main.py`, `workflow_converter.py` e `Face Swap Colagem Rosto v15.json` devem permanecer juntos na pasta do projeto.

## Como usar

1. Execute o aplicativo.
2. Selecione a foto de referência.
3. Pinte em vermelho a cabeça que será usada como referência.
4. Adicione uma ou mais fotos com os rostos de origem.
5. Ajuste as opções disponíveis e clique em **PROCESSAR**.
6. Os resultados serão salvos na pasta escolhida. O caminho padrão é `E:\ComfyUI\ComfyUI\output\FaceSwapApp`.

## ComfyUI

O aplicativo usa o ComfyUI local na porta `8188`. A configuração atual espera encontrar:

- `E:\ComfyUI\ComfyUI`
- `E:\ComfyUI\python_embeded\python.exe`

Se o ComfyUI não estiver aberto, o aplicativo tenta iniciá-lo em segundo plano.

## Modelos e nós do workflow

O workflow depende dos modelos e nós personalizados instalados no ComfyUI, incluindo:

- FLUX.2 Klein 4B, Qwen 3 4B e FLUX.2 VAE
- SAM3
- 2x Lexica RRDBNet Sharp
- RulZ Nodes, WAS Node Suite, Easy SAM3, NaturalFaceRestore, GGUF e rgthree

A versão atual do workflow não possui um nó de LoRA ativo.

## Contribuição

Contribuições, correções e melhorias são bem-vindas. Consulte [CONTRIBUTING.md](CONTRIBUTING.md).