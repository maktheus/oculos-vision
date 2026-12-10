# Plano: uso assistivo para pessoas cegas (ideia, não implementado)

Registro de uma ideia discutida em 2026-12-10. Nada aqui está implementado.
O foco atual do projeto continua sendo contar pessoas na foto dos óculos
(ver `setup_guide.md` e `investigacao_protocolo_ble.md`).

## Ideia

Pessoas cegas costumam usar óculos escuros. Estes óculos têm câmera, podem
receber lente escura (a troca é só estética, a câmera precisa ficar livre
e apontada para frente) e aparecem no Windows como fone (AVRCP), então o
aviso falado pode sair no alto-falante deles.

1. **Ônibus:** no ponto, o óculos reconhece o número da linha na frente do
   ônibus (letreiro em cima) e avisa quando chega o ônibus do usuário.
2. **Travessia:** avisar sobre veículos e semáforo ao atravessar a rua.
   Motivação: um colega cego foi atropelado porque o motorista não
   reduziu a velocidade.

## Limites do hardware atual (medidos)

- Foto sob demanda, não vídeo. Via RD Glass: botão físico, depois
  Wi-Fi + FTP, ~4 s ponta a ponta no teste real (`investigacao_protocolo_ble.md`, seção 8).
- Depende de um PC Windows com Wi-Fi e Bluetooth. Na rua isso exige app
  Android ou mini-computador na mochila.
- Bateria baixa (13–14%) deixou a conexão lenta e variável: connect de 7,5 s a 19,9 s.

## Ônibus: viável, em fases

0. **Validar a captura:** óculos carregados, medir segundos por foto e resolução real.
1. **Leitura do número, offline:** 20–30 fotos de ônibus em pontos e
   distâncias diferentes. Pipeline: YOLO (classe `bus`, já existe) →
   recorte da parte de cima da frente → OCR em ONNX (ex.: RapidOCR, sem
   PyTorch) → comparar com a lista de linhas do usuário. Critério: a
   distância máxima em que o número ainda é lido.
2. **Aviso:** voz pt-BR pelo alto-falante dos óculos ("ônibus 175 chegando").
3. **Fora do PC:** app Android ou mini-computador. É a decisão grande.

Complemento: GPS/API pública de ônibus da cidade (em São Paulo, Olho Vivo
da SPTrans) costuma ser mais confiável que visão para "o ônibus está
chegando". A visão confirma que o ônibus parado é o da linha. Falta saber a cidade.

## Travessia: não prometido com este hardware

Exige vídeo contínuo e resposta em décimos de segundo; estes óculos dão
uma foto a cada alguns segundos. Um "pode atravessar" errado ou atrasado
é pior que nenhum aviso.

- Só informar ("semáforo de pedestres detectado", "veículo próximo"),
  nunca autorizar a travessia.
- Foco em visibilidade: colete, luz piscante, bengala branca bem visível.
- Se virar prioridade: câmera do celular no peito (vídeo contínuo), óculos só para áudio.
- Testar com usuários cegos reais e, idealmente, com associação de deficientes visuais.

## Existem alternativas prontas

Be My Eyes, Seeing AI e Lookout já fazem leitura de texto e descrição de
cena em celular. Vale conhecê-los antes de construir o equivalente.
