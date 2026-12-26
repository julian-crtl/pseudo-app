"""Verkleinert das Sprachmodell nobody-pii-de für die App (nur beim Entwickeln, braucht torch, gliner und onnx).

    python werkzeug_modell.py <Ordner mit dem Originalmodell> <Zielordner>

Original: https://huggingface.co/naeyn/nobody-pii-de, Revision 311329838bba75d974be36b042af7836f99b30fa, Apache-2.0
Die Worttabelle wird mit 8, alle übrigen Gewichte mit 16 statt 32 Bit gespeichert. Gerechnet wird mit 32 Bit.
Gemessen: gleiche Funde wie das Original; 8 Bit für alle Gewichte wäre kaum kleiner und verändert einzelne Funde.
"""
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper


def shrink_embedding(model: onnx.ModelProto) -> None:
    """Worttabelle: 8 Bit mit eigenem Maßstab je Wort."""
    graph = model.graph
    table = max(graph.initializer, key=lambda t: len(t.raw_data))
    users = [n for n in graph.node if table.name in n.input]
    assert len(users) == 1 and users[0].op_type == "Gather", [n.op_type for n in users]
    weights = numpy_helper.to_array(table)
    scale = np.maximum(np.abs(weights).max(1, keepdims=True), 1e-9) / 127
    small = np.round(weights / scale).astype(np.int8)
    graph.initializer.remove(table)
    graph.initializer.extend([numpy_helper.from_array(small, "worte"), numpy_helper.from_array(scale.astype(np.float32), "worte_mass")])
    node, at = users[0], list(graph.node).index(users[0])
    ids, out = node.input[1], node.output[0]
    graph.node.remove(node)
    for offset, new in enumerate([helper.make_node("Gather", ["worte", ids], ["worte_i8"], axis=0),
                                  helper.make_node("Cast", ["worte_i8"], ["worte_f"], to=TensorProto.FLOAT),
                                  helper.make_node("Gather", ["worte_mass", ids], ["worte_s"], axis=0),
                                  helper.make_node("Mul", ["worte_f", "worte_s"], [out])]):
        graph.node.insert(at + offset, new)


def halve(model: onnx.ModelProto) -> None:
    """Übrige Gewichte mit 16 Bit speichern; beim Laden werden daraus wieder 32 Bit."""
    graph, casts = model.graph, []
    for table in [t for t in graph.initializer if t.data_type == TensorProto.FLOAT and len(t.raw_data) > 4096 and t.name != "worte_mass"]:
        weights = numpy_helper.to_array(table)
        assert np.abs(weights).max() < 65000
        name = table.name
        graph.initializer.remove(table)
        graph.initializer.append(numpy_helper.from_array(weights.astype(np.float16), name + "_16"))
        casts.append(helper.make_node("Cast", [name + "_16"], [name], to=TensorProto.FLOAT))
    for node in reversed(casts):
        graph.node.insert(0, node)


def main(source: Path, target: Path) -> None:
    from gliner import GLiNER
    target.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        GLiNER.from_pretrained(str(source), local_files_only=True).export_to_onnx(tmp, opset=19)
        model = onnx.load(Path(tmp) / "model.onnx")
        shutil.copy(Path(tmp) / "tokenizer.json", target / "tokenizer.json")
    shrink_embedding(model)
    halve(model)
    onnx.checker.check_model(model)
    # Gewichte in eigener Datei: beim Laden braucht die App so rund 500 MB weniger Arbeitsspeicher
    (target / "modell.bin").unlink(missing_ok=True)
    onnx.save_model(model, target / "modell.onnx", save_as_external_data=True, all_tensors_to_one_file=True,
                    location="modell.bin", size_threshold=4096)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
