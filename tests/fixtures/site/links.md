Artists [Tom & Jerry](https://example.org/artist.php?artistname=Tom%20%26%20Jerry) and [AC/DC](https://example.org/artist.php?artistname=AC%2FDC).

User [bob](https://example.org/user.php?action=search&search=bob), [a+b#c](https://example.org/user.php?action=search&search=a%2Bb%23c) and [Ana Maria](https://example.org/user.php?action=search&search=Ana%20Maria).

Rules [2.1.1](https://example.org/rules.php?p=upload#r2.1.1), [2.1.2](https://example.org/rules.php?p=upload#r2.1.2) and [1.1](https://example.org/rules.php?p=upload#h1.1).

Wiki [Tom & Jerry](https://example.org/wiki.php?action=article&name=Tom%20%26%20Jerry) and [a/b+c#d](https://example.org/wiki.php?action=article&name=a%2Fb%2Bc%23d).

Names with brackets: [a)(b](https://example.org/artist.php?artistname=a%29%28b) and [x\](y](https://example.org/user.php?action=search&search=x%5D%28y).

Raw: \[artist\]Tom\[/artist\] \[user\]bob\[/user\] \[rule\]1.1\[/rule\]

Not rules: \[rule\]a b\[/rule\], \[rule\]r\[/rule\], \[rule\]x\[/rule\] and \[rule\]R2.1\[/rule\].

Unclosed: \[rule\]2.1 and [Tom](https://example.org/artist.php?artistname=Tom)

Over lines: [Tom Jerry](https://example.org/artist.php?artistname=Tom%20Jerry) and [a b](https://example.org/user.php?action=search&search=a%20b).
