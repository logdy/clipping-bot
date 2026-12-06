"""Set de test real pentru transcriere: locurile suspecte din clipuri (cuvinte nesigure, diferente
fata de subtitrarea YouTube), verificate de om pe sunet, apoi folosite ca sa masuram orice
schimbare a transcrierii (alt model, alte setari) inainte s-o punem in bot.

  python -m clipbot verifica             -> cauta locurile si deschide pagina de verificare
  python -m clipbot evalueaza-transcriere --model large-v3-turbo --model <alt model>
"""
