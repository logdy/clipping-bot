"""AuraClipping Web: produsul plătit (site + credite + plăți + coada pentru nodurile de procesare).

Separat de Studio-ul local (`clipbot/studio`). Site-ul NU importă `clipbot`: procesarea video o face
nodul (`web/nod.py`), care rulează pe un calculator cu GPU și IP de acasă (YouTube blochează IP-urile
de server) și ia lucrările de aici prin HTTPS."""
