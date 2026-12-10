Moves the `Sprite2D` by `offset`. Calls `Node3D.hide()`, or `hide()` in the same class.\
See `Node2D.scale`, `Node.renamed`, `Color.RED` and `Mesh.ArrayType`.\
Uses `@GDScript.@rpc`, `Color.Color()`, `Color.operator *` and `Label.font`.\
Constants live in `@GlobalScope`, and `Node.queue_free()` reads too.\
Override `_ready()` and `Node._process()`, with `_delta`.\
Returns an `int`, a `float` or a `bool`, all classes.\
**Note:** `Color` is a class, and red is a color tag.\
Use `array[0]` or press <kbd>Ctrl + C</kbd>. `[Color]` stays code.\
Skipped by the checker: `draw_*` and `a[b]c`.

```gdscript
var skipped = true
```

```gdscript
print("skipped")
```

```csharp
GD.Print("skipped");
```

```gdscript
var points = [Vector2(0, 0), Vector2(1, 1)]
```

```text
Plain text, with no highlighting.
```

```gdscript
print("hello")
```

```csharp
GD.Print("hello");
```

[Godot](https://godotengine.org)\
A new line, and \[b\] as text.\
\[method a b\] has a space and \[operator Array.operator \[\]\] a bracket, so both stay text.\
\[class\]x\[/class\] is text too.
