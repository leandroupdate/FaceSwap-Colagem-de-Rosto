# Face Swap - Colagem de Rosto

Aplicativo Windows para executar o workflow Face Swap Colagem Rosto v15 usando a instalação local do ComfyUI.

## Como usar
1. Execute FaceSwapColagemRosto.exe.
2. Selecione a foto de referência.
3. Pinte em vermelho a cabeça que será usada como referência. A área pintada representa a máscara selecionada no workflow.
4. Adicione uma ou mais fotos com os rostos de origem.
5. Mantenha as opções de recorte e reintegração conforme desejar.
6. Clique em PROCESSAR. Cada foto da lista será processada em sequência.
7. Os resultados serão salvos na pasta escolhida. Por padrão: E:\ComfyUI\ComfyUI\output\FaceSwapApp.

## ComfyUI
O aplicativo verifica a porta local 8188. Se o ComfyUI não estiver aberto, tenta iniciá-lo em segundo plano, sem janela de terminal. O aplicativo não fecha o ComfyUI ao ser encerrado.

O aplicativo espera encontrar a instalação em:
- E:\ComfyUI\ComfyUI
- E:\ComfyUI\python_embeded\python.exe

## Dependências do workflow
O fluxo utiliza os modelos e nós personalizados já instalados no ComfyUI:
- FLUX.2 Klein 4B
- Qwen 3 4B
- FLUX.2 VAE
- SAM3
- 2x Lexica RRDBNet Sharp
- RulZ Nodes, WAS Node Suite, Easy SAM3, NaturalFaceRestore, GGUF e rgthree

A versão atual do JSON não possui um nó de LoRA ativo. O aplicativo mantém o workflow como está, sem adicionar uma LoRA diferente.

## Distribuição
Mantenha o executável e a pasta _internal juntos. Não mova o EXE para fora da pasta do aplicativo.
