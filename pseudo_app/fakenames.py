"""Bausteine für realistische Ersatznamen (bewusst eher seltene Nachnamen)."""
FEMALE = """Adele Alma Amelie Annika Antonia Beate Birte Carla Carolin Charlotte Clara Constanze
Cornelia Dagmar Dorothea Edda Elena Elisa Emilia Esther Eva Fenja Franziska Frieda Friederike Greta
Hanna Hedwig Helena Henriette Ida Ilse Imke Ines Isabel Johanna Josefine Judith Karoline Katharina
Klara Leonie Liane Linda Lotte Luise Magdalena Margarete Marlene Mathilda Merle Mira Nele Nora
Paula Pauline Philippa Ricarda Romy Rosalie Selma Silke Sophie Svenja Tabea Theresa Ulrike Undine
Valerie Vera Viktoria Wiebke""".split()
MALE = """Adrian Albert Anton Arne August Bastian Benedikt Bernd Bjarne Bruno Carsten Clemens
Conrad Cornelius David Dietmar Eberhard Edgar Emil Enno Erik Ernst Eugen Fabian Falk Ferdinand
Friedrich Georg Gregor Gustav Hannes Hartmut Hendrik Henning Holger Hugo Ingo Jannis Jasper Joachim
Johann Jonathan Julius Kaspar Klaas Konstantin Korbinian Lennart Leopold Lorenz Ludwig Magnus Marius
Matthis Moritz Niklas Oskar Otto Philipp Quirin Raphael Roland Ruben Rudolf Severin Simon Sören
Theodor Thilo Tobias Torben Valentin Viktor Volker Wendelin Wilhelm""".split()
NEUTRAL = """Alex Bente Charlie Eike Jona Jule Kim Kaya Lou Luca Marlin Mika Noa Quinn Robin
Sascha Toni""".split()
LAST = """Achterberg Adlerstein Ahornfeld Altendorf Amselhoff Aschauer Auerswald Bachmeier Balthusen
Beerbaum Bergedorf Birkental Blankenau Blumenroth Bornstedt Brackwede Brandhorst Breitenbach
Brunnthaler Buchwald Dahlhaus Dannenfels Dornbusch Dreesen Ebersbach Eichhorst Eisenlohr Elmenhoff
Erlbacher Eschweiler Falkenau Feldhusen Fichtner Finkenwerder Flachsbart Föhrenbach Freudental
Friedland Fuhrberg Gansewig Gerstenkorn Goldacker Grabenhorst Greifenau Grünbeck Habichtswald
Hagedorn Haferkamp Hainbuch Hartenfels Haselhorst Heidkamp Hellinger Herbstreit Hirschau Hohenwald
Holtmeier Honigmann Hopfgarten Ibenthal Immergrün Jagdfeld Kaltwasser Kastanienberg Kieselbach
Kirschstein Kleefeld Kornblum Kranichfeld Kupferberg Lärchenau Landauer Lerchenfeld Lichtenau
Lilienthal Lindhorst Löwenau Maibaum Marienfeld Mispelbaum Mittenwald Mohnhaupt Moosbrugger
Mühlental Nachtigall Nebelung Niederau Nussbaumer Oberkirch Ohlendorf Osterkamp Pappelau
Perlbach Pfauenberg Quellmann Querfurt Rabenhorst Rautenberg Rehwinkel Reiherstieg Riedmoser
Rosengart Rothenbach Sandhagen Schlehdorn Schneefeld Schwalbach Seerose Silberhorn Sommerkorn
Sonnleitner Sperlingshof Steinbrück Sternau Storchmann Talheimer Tannhuber Taubenreuth Thalbach
Uhlenhorst Ulmenhof Veilchenau Wacholder Waldorf Weidenbach Weingartner Wiesental Wildgruber
Winterfeld Wolkenstein Zeisigau Ziegelroth Zirbelwald""".split()
# Reserve, falls die Liste oben aufgebraucht ist: zusammengesetzte Nachnamen
FRONT = """Ahorn Amsel Berg Birken Blumen Buchen Dohlen Eichen Erlen Eschen Falken Feld Fichten
Finken Ginster Hasel Heide Holunder Kiefern Kranich Lerchen Linden Mohn Moos Nebel Pappel Quellen
Reiher Schilf Silber Sommer Specht Tannen Ulmen Wald Weiden Wiesen Winter""".split()
BACK = """acker au bach beck berg brink brück bühl burg feld furt garten grund hagen heim hof holt
horst kamp leitner moor reuth ried roth see stein tal thal wald wang wiese""".split()
