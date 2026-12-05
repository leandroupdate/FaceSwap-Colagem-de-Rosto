# Como contribuir

Obrigado pelo interesse em melhorar o FaceSwap — Colagem de Rosto!

## Antes de começar

1. Abra uma issue descrevendo o problema ou a melhoria.
2. Para mudanças maiores, aguarde alinhamento antes de investir trabalho.
3. Não envie fotos pessoais, imagens de clientes, modelos de IA, arquivos de credenciais ou dados privados.

## Desenvolvimento

1. Faça um fork do repositório.
2. Crie uma branch para sua alteração:
   ```bash
   git checkout -b melhoria/nome-da-melhoria
   ```
3. Faça alterações pequenas e explique o motivo.
4. Teste em uma instalação local do ComfyUI com os nodes e modelos necessários.
5. Abra um Pull Request descrevendo o que mudou, como testar e eventuais limitações.

## Boas práticas

- Preserve a compatibilidade com o workflow v15, salvo quando a mudança exigir explicitamente outra versão.
- Não inclua caminhos absolutos da sua máquina; prefira configuração por variáveis de ambiente.
- Não adicione modelos, imagens de teste privadas, executáveis ou pastas de ambiente virtual.
- Ao alterar o workflow, informe os custom nodes e modelos adicionais necessários.
- Inclua mensagens de erro claras e mantenha a interface em português quando apropriado.

## Licença

O projeto ainda não possui uma licença definida. Até que o mantenedor publique uma licença, não presuma permissões de redistribuição ou uso.
