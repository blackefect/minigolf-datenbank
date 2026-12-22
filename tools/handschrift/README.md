# Ziffernmodell für Spielzettel

`api/digits.onnx` wurde mit diesen Skripten trainiert (für den Betrieb der App nicht nötig):
`data.py` bereitet MNIST, Pendigits und UJI Pen Characters auf, `train.py` trainiert auf MNIST und Pendigits und
exportiert das ONNX-Modell, `bench.py` misst die Erkennung an künstlich erzeugten Zettelfotos.
Datensätze liegen unter `/d`, Skripte unter `/w`, `api/` unter `/api`.
