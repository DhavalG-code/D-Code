from collections.abc import Callable

Responder = Callable[[], bool]


class KeyboardLayerStack:
    def __init__(self) -> None:
        self._stack: list[str] = ["base"]
        self._responders: dict[str, Responder] = {}

    def push(self, layer_id: str, responder: Responder | None = None) -> None:
        if responder is not None:
            self._responders[layer_id] = responder
        if layer_id not in self._stack:
            self._stack.append(layer_id)

    def pop(self, layer_id: str) -> None:
        self._responders.pop(layer_id, None)
        self._stack = [layer for layer in self._stack if layer != layer_id]

    def is_top_layer(self, layer_id: str) -> bool:
        return not self._stack or self._stack[-1] == layer_id

    def set_responder(self, layer_id: str, responder: Responder | None) -> None:
        if responder is None:
            self._responders.pop(layer_id, None)
        else:
            self._responders[layer_id] = responder

    def handle_ctrl_c(self) -> bool:
        for layer_id in reversed(self._stack):
            responder = self._responders.get(layer_id)
            if responder and responder():
                return True
        return False
