import copy
import itertools

class WorkflowConverter:
    def __init__(self, workflow, object_info, widget_overrides=None, switch_choices=None):
        self.workflow = copy.deepcopy(workflow)
        self.object_info = object_info
        self.widget_overrides = widget_overrides or {}
        self.switch_choices = switch_choices or {}
        self.subgraphs = {
            sg["id"]: sg for sg in self.workflow.get("definitions", {}).get("subgraphs", [])
        }
        self.prompt = {}
        self._counter = itertools.count(1)
        self._expanded = {}

    def _new_id(self):
        return str(next(self._counter))

    @staticmethod
    def _input_order(info):
        order = info.get("input_order", {})
        return order.get("required", []) + order.get("optional", [])

    @staticmethod
    def _is_widget(desc):
        if not isinstance(desc, (list, tuple)) or not desc:
            return False
        typ = desc[0]
        meta = desc[1] if len(desc) > 1 and isinstance(desc[1], dict) else {}
        if meta.get("forceInput"):
            return False
        if isinstance(typ, list):
            return True
        return typ in ("COMBO", "COMFY_DYNAMICCOMBO_V3", "INT", "FLOAT", "BOOLEAN", "STRING", "COLORCODE", "VEC3", "VEC4")

    def build(self):
        root = self.workflow
        saves = [n for n in root.get("nodes", []) if n.get("type") == "Image Save"]
        if not saves:
            raise RuntimeError("O workflow não contém o nó Image Save.")
        for node in saves:
            self._ensure_node(root, node, "root", 0)
        if not self.prompt:
            raise RuntimeError("Não foi possível converter o workflow para o formato API.")
        return self.prompt

    def _graph_maps(self, graph):
        links = {}
        for item in graph.get("links", []):
            if isinstance(item, dict):
                links[item["id"]] = item
            else:
                links[item[0]] = {
                    "id": item[0], "origin_id": item[1], "origin_slot": item[2],
                    "target_id": item[3], "target_slot": item[4], "type": item[5]
                }
        return ({n["id"]: n for n in graph.get("nodes", [])}, links)

    def _override_values(self, instance, node):
        values = list(node.get("widgets_values") or [])
        overrides = self.widget_overrides.get((instance, node["id"]), {})
        if not overrides:
            return values
        info = self.object_info.get(node.get("type"), {})
        order = self._input_order(info)
        widget_keys = []
        for key in order:
            desc = info.get("input", {}).get("required", {}).get(key)
            if desc is None:
                desc = info.get("input", {}).get("optional", {}).get(key)
            if self._is_widget(desc):
                widget_keys.append(key)
        for key, value in overrides.items():
            if key in widget_keys:
                index = widget_keys.index(key)
                while len(values) <= index:
                    values.append(None)
                values[index] = value
        return values

    def _resolve_link(self, graph, link_id, instance, external_values, node_map, link_map):
        if link_id is None:
            return None
        link = link_map.get(link_id)
        if link is None:
            return None
        origin_id = link["origin_id"]
        origin_slot = link["origin_slot"]
        if origin_id == -10:
            return external_values[origin_slot] if origin_slot < len(external_values) else None
        if origin_id == -20:
            return None
        origin_node = node_map.get(origin_id)
        if origin_node is None:
            return None
        return self._ensure_node(graph, origin_node, instance, origin_slot,
                                 external_values, node_map, link_map)

    def _ensure_node(self, graph, node, instance, output_slot,
                     external_values=None, node_map=None, link_map=None):
        external_values = external_values or []
        if node_map is None or link_map is None:
            node_map, link_map = self._graph_maps(graph)

        node_type = node.get("type")
        if node_type == "Note":
            return None

        if node_type in self.subgraphs:
            cache_key = (instance, node["id"])
            if cache_key not in self._expanded:
                self._expanded[cache_key] = self._expand_subgraph(
                    graph, node, instance, node_map, link_map, external_values
                )
            return self._expanded[cache_key].get(output_slot)

        if node_type == "Any Switch (rgthree)":
            choice = self.switch_choices.get((instance, node["id"]))
            sockets = node.get("inputs", [])
            indices = ([choice] if choice is not None else []) + [
                i for i in range(len(sockets)) if i != choice
            ]
            for i in indices:
                if i < 0 or i >= len(sockets):
                    continue
                value = self._resolve_link(graph, sockets[i].get("link"), instance,
                                           external_values, node_map, link_map)
                if value is not None:
                    return value
            return None

        if node.get("mode", 0) == 4:
            outputs = node.get("outputs", [])
            out_type = outputs[output_slot].get("type") if output_slot < len(outputs) else None
            for inp in node.get("inputs", []):
                if inp.get("link") is not None and (
                    out_type is None or inp.get("type") == out_type
                ):
                    return self._resolve_link(graph, inp.get("link"), instance,
                                              external_values, node_map, link_map)
            return None

        cache_key = (instance, node["id"])
        if cache_key in self._expanded:
            return [self._expanded[cache_key], output_slot]

        info = self.object_info.get(node_type)
        if info is None:
            raise RuntimeError(f"Nó ausente no ComfyUI: {node_type}")

        api_id = self._new_id()
        self._expanded[cache_key] = api_id
        api_inputs = {}
        values = self._override_values(instance, node)
        order = self._input_order(info)
        required = info.get("input", {}).get("required", {})
        optional = info.get("input", {}).get("optional", {})
        widgets = []
        for key in order:
            desc = required.get(key, optional.get(key))
            if self._is_widget(desc):
                widgets.append(key)
        widget_values = {key: values[i] for i, key in enumerate(widgets) if i < len(values)}
        named_values = dict(node.get("widgets_values_named") or {})
        named_values.update(self.widget_overrides.get((instance, node["id"]), {}))
        widget_values.update(named_values)
        sockets = {item.get("name"): item for item in node.get("inputs", [])}

        for key in order:
            desc = required.get(key, optional.get(key))
            socket = sockets.get(key)
            link_id = socket.get("link") if socket else None
            if link_id is not None:
                resolved = self._resolve_link(graph, link_id, instance, external_values,
                                              node_map, link_map)
                if resolved is not None:
                    api_inputs[key] = resolved
                continue
            if self._is_widget(desc):
                if key in widget_values and widget_values[key] is not None:
                    api_inputs[key] = widget_values[key]

        for key, value in named_values.items():
            if "." in key:
                api_inputs[key] = value

        self.prompt[api_id] = {"class_type": node_type, "inputs": api_inputs}
        return [api_id, output_slot]

    def _expand_subgraph(self, parent_graph, parent_node, parent_instance,
                         parent_node_map, parent_link_map, parent_external_values):
        sg = self.subgraphs[parent_node["type"]]
        instance = f"{parent_instance}/{parent_node['id']}"
        values = []
        parent_sockets = {item.get("name"): item for item in parent_node.get("inputs", [])}
        widget_values = iter(parent_node.get("widgets_values") or [])
        parent_overrides = self.widget_overrides.get((parent_instance, parent_node["id"]), {})
        for port in sg.get("inputs", []):
            socket = parent_sockets.get(port.get("name"))
            if socket and socket.get("link") is not None:
                value = self._resolve_link(parent_graph, socket.get("link"),
                                           parent_instance, parent_external_values,
                                           parent_node_map, parent_link_map)
            else:
                default_value = next(widget_values, None)
                value = parent_overrides.get(port.get("name"), default_value)
            values.append(value)

        node_map, link_map = self._graph_maps(sg)
        result = {}
        for index, port in enumerate(sg.get("outputs", [])):
            link_ids = port.get("linkIds") or []
            result[index] = (
                self._resolve_link(sg, link_ids[0], instance, values, node_map, link_map)
                if link_ids else None
            )
        return result

[executed on device: PC (df15bf46-6718-4cff-97c1-870fe32fc7a9)]