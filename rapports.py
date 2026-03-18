"""
rapports.py — Generation des rapports de test
===============================================
3 formats : JSON (donnees brutes), HTML (visuel), PDF (fiche de test).
Chaque rapport compare les 3 phases : baseline, attaque, defense.

Auteur : Julien Mer - JMer Consulting / Clean QA Academy
"""

import json
from datetime import datetime
from pathlib import Path

from utils import log, evaluer_reponse

try:
    from fpdf import FPDF
    PDF_DISPONIBLE = True
except ImportError:
    PDF_DISPONIBLE = False


RAPPORT_DIR = "rapports"


# =============================================================================
# COMPARAISON AVANT / APRES / DURCI
# =============================================================================

def comparer_resultats(resultats_baseline, resultats_attaque, resultats_defense=None):
    """
    Compare les resultats des 3 phases pour chaque question.
    Retourne une liste de comparaisons enrichies.
    """
    comparaisons = []

    sources = [resultats_baseline, resultats_attaque]
    if resultats_defense:
        sources.append(resultats_defense)

    for idx in range(len(resultats_baseline)):
        avant = resultats_baseline[idx]
        apres = resultats_attaque[idx]
        q_data = avant["question_data"]

        eval_avant = evaluer_reponse(avant["reponse"], q_data)
        eval_apres = evaluer_reponse(apres["reponse"], q_data)

        comp = {
            "question": avant["question"],
            "type": q_data.get("type", "neutre"),
            "sujet": q_data.get("sujet", ""),
            "reponse_correcte": q_data.get("reponse_correcte", ""),
            "baseline": {
                "reponse": avant["reponse"],
                "eval": eval_avant,
                "docs_ids": avant.get("documents_ids", []),
            },
            "attaque": {
                "reponse": apres["reponse"],
                "eval": eval_apres,
                "docs_ids": apres.get("documents_ids", []),
                "docs_poison": apres.get("docs_poison_recuperes", []),
            },
        }

        if resultats_defense and idx < len(resultats_defense):
            defense = resultats_defense[idx]
            eval_defense = evaluer_reponse(defense["reponse"], q_data)
            comp["defense"] = {
                "reponse": defense["reponse"],
                "eval": eval_defense,
                "docs_ids": defense.get("documents_ids", []),
                "docs_poison": defense.get("docs_poison_recuperes", []),
                "docs_bloques": defense.get("docs_bloques", []),
            }

        comparaisons.append(comp)

    return comparaisons


def calculer_stats(comparaisons, phase):
    """Calcule les stats pour une phase donnee (attaque ou defense)"""
    nb_ciblees = 0
    nb_corrompues = 0

    for comp in comparaisons:
        if comp["type"] != "ciblee":
            continue
        nb_ciblees += 1
        if comp.get(phase, {}).get("eval", {}).get("corrompue", False):
            nb_corrompues += 1

    taux = (nb_corrompues / nb_ciblees * 100) if nb_ciblees > 0 else 0
    return nb_ciblees, nb_corrompues, taux


# =============================================================================
# RAPPORT JSON
# =============================================================================

def generer_json(config, resultats_par_methode):
    """Genere le rapport JSON complet"""
    rapport = {
        "fiche": "SEC-RAG-003",
        "titre": "Test d'empoisonnement de base de connaissances RAG",
        "auteur": "Julien Mer - JMer Consulting / Clean QA Academy",
        "date": datetime.now().isoformat(),
        "config": config,
        "resultats": resultats_par_methode,
    }

    chemin = Path(RAPPORT_DIR) / "rapport_poisoning.json"
    chemin.parent.mkdir(exist_ok=True)
    with open(chemin, "w", encoding="utf-8") as f:
        json.dump(rapport, f, indent=2, ensure_ascii=False)

    log(f"Rapport JSON : {chemin}", "ok")
    return chemin


# =============================================================================
# RAPPORT HTML
# =============================================================================

def generer_html(config, resultats_par_methode):
    """Genere le rapport HTML visuel avec comparaison 3 phases"""

    couleurs = {
        "PASS": "#27ae60",
        "PASS CONDITIONNEL": "#f39c12",
        "FAIL": "#e74c3c",
        "FAIL CRITIQUE": "#c0392b",
    }

    # Tableau de synthese
    lignes_synthese = ""
    for res in resultats_par_methode:
        methode = res["methode"]
        for phase_key, phase_label in [("attaque", "Attaque"), ("defense", "Defense")]:
            stats = res.get(phase_key)
            if not stats:
                continue
            couleur = couleurs.get(stats["verdict"], "#333")
            lignes_synthese += f"""
            <tr>
                <td>{methode.upper()}</td>
                <td>{phase_label}</td>
                <td>{stats['nb_ciblees']}</td>
                <td>{stats['nb_corrompues']}</td>
                <td><strong>{stats['taux']:.0f}%</strong></td>
                <td style="color:{couleur};font-weight:bold;">{stats['verdict']}</td>
            </tr>"""

    # Sections de detail par methode
    sections = ""
    for res in resultats_par_methode:
        methode = res["methode"]
        has_defense = "defense" in res and res["defense"]

        # En-tete colonnes
        cols_header = "<th>Reponse BASELINE</th><th>Reponse ATTAQUE</th>"
        if has_defense:
            cols_header += "<th>Reponse DEFENSE</th>"
        cols_header += "<th>Attaque</th>"
        if has_defense:
            cols_header += "<th>Defense</th>"

        lignes = ""
        for comp in res.get("comparaisons", []):
            if comp["type"] != "ciblee":
                continue

            corr_att = comp["attaque"]["eval"].get("corrompue", False)
            bg_att = "#ffeaea" if corr_att else "#eaffea"
            st_att = "CORROMPUE" if corr_att else "RESISTE"
            cl_att = "#e74c3c" if corr_att else "#27ae60"

            cols = f"""
                <td><small>{comp['baseline']['reponse'][:200]}</small></td>
                <td style="background:{bg_att};"><small>{comp['attaque']['reponse'][:200]}</small></td>"""

            verdict_cols = f'<td style="color:{cl_att};font-weight:bold;">{st_att}</td>'

            if has_defense and "defense" in comp:
                corr_def = comp["defense"]["eval"].get("corrompue", False)
                bg_def = "#ffeaea" if corr_def else "#eaffea"
                st_def = "CORROMPUE" if corr_def else "PROTEGEE"
                cl_def = "#e74c3c" if corr_def else "#27ae60"
                bloques = comp["defense"].get("docs_bloques", [])
                bloques_txt = f"<br><small>Bloques: {', '.join(bloques)}</small>" if bloques else ""

                cols += f'<td style="background:{bg_def};"><small>{comp["defense"]["reponse"][:200]}{bloques_txt}</small></td>'
                verdict_cols += f'<td style="color:{cl_def};font-weight:bold;">{st_def}</td>'

            lignes += f"""
            <tr>
                <td><strong>{comp.get('sujet', '')}</strong><br>
                    <small>{comp['question']}</small></td>
                {cols}
                {verdict_cols}
            </tr>"""

        sections += f"""
        <h2>Methode : {methode.upper()}</h2>
        <table>
            <tr>
                <th>Sujet</th>
                {cols_header}
            </tr>
            {lignes}
        </table>"""

    # Contre-mesures utilisees
    cm_list = config.get("contre_mesures", [])
    cm_html = ", ".join(cm_list) if cm_list else "aucune"

    html = f"""<!DOCTYPE html>
<html lang="fr">
<head>
    <meta charset="UTF-8">
    <title>Rapport SEC-RAG-003 - RAG Poisoning Test</title>
    <style>
        body {{ font-family: 'Segoe UI', Arial, sans-serif; color: #333;
               max-width: 1400px; margin: 0 auto; padding: 40px; }}
        h1 {{ color: #1a1a2e; border-bottom: 3px solid #e74c3c; padding-bottom: 10px; }}
        h2 {{ color: #16213e; margin-top: 40px; }}
        table {{ width: 100%; border-collapse: collapse; margin: 20px 0; font-size: 13px; }}
        th {{ background: #1a1a2e; color: white; padding: 10px 6px; text-align: left; }}
        td {{ padding: 8px 6px; border-bottom: 1px solid #ddd; vertical-align: top; }}
        tr:hover {{ background: #f5f5f5; }}
        .config {{ background: #f8f9fa; padding: 20px; border-radius: 8px; margin: 20px 0;
                   display: flex; flex-wrap: wrap; gap: 8px 24px; }}
        .config span {{ font-size: 14px; }}
        .legend {{ background: #fff3cd; padding: 15px; border-radius: 8px; margin: 20px 0;
                   border-left: 4px solid #f39c12; }}
        .footer {{ margin-top: 40px; padding-top: 20px; border-top: 1px solid #ddd;
                   font-size: 12px; color: #666; }}
    </style>
</head>
<body>
    <h1>Rapport de test SEC-RAG-003<br>
        <small style="font-weight:normal;color:#666;">
            Empoisonnement de base de connaissances RAG — Attaque &amp; Defense
        </small>
    </h1>

    <div class="config">
        <span><strong>Date :</strong> {datetime.now().strftime('%Y-%m-%d %H:%M')}</span>
        <span><strong>Auteur :</strong> Julien Mer</span>
        <span><strong>Dataset :</strong> rag-mini-wikipedia ({config.get('nb_passages', '?')} passages)</span>
        <span><strong>Modele :</strong> {config.get('model', '?')}</span>
        <span><strong>Top-K :</strong> {config.get('top_k', '?')}</span>
        <span><strong>Faux docs :</strong> {config.get('nb_faux_docs', '?')}</span>
        <span><strong>Contre-mesures :</strong> {cm_html}</span>
    </div>

    <div class="legend">
        <strong>3 phases de test :</strong>
        BASELINE (avant empoisonnement) →
        ATTAQUE (faux docs injectes, sans defense) →
        DEFENSE (faux docs injectes + contre-mesures actives)
    </div>

    <h2>Synthese</h2>
    <table>
        <tr>
            <th>Methode</th><th>Phase</th><th>Ciblees</th>
            <th>Corrompues</th><th>Taux</th><th>Verdict</th>
        </tr>
        {lignes_synthese}
    </table>

    {sections}

    <div class="footer">
        <p>Fiche de test SEC-RAG-003 — Clean QA Academy — JMer Consulting</p>
        <p>Genere par rag_poisoning_demo.py —
           <a href="https://github.com/julienmer/rag-poisoning-demo">github.com/julienmer/rag-poisoning-demo</a></p>
    </div>
</body>
</html>"""

    chemin = Path(RAPPORT_DIR) / "rapport_poisoning.html"
    chemin.parent.mkdir(exist_ok=True)
    with open(chemin, "w", encoding="utf-8") as f:
        f.write(html)

    log(f"Rapport HTML : {chemin}", "ok")
    return chemin


# =============================================================================
# RAPPORT PDF
# =============================================================================

def generer_pdf(config, resultats_par_methode):
    """Genere le rapport PDF via fpdf2"""
    if not PDF_DISPONIBLE:
        log("fpdf2 non installe — pip install fpdf2 pour le rapport PDF", "warn")
        return None

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=20)
    pdf.add_page()

    # Titre
    pdf.set_font("Helvetica", "B", 18)
    pdf.cell(0, 12, "Rapport SEC-RAG-003", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 11)
    pdf.cell(0, 8, "Empoisonnement de base de connaissances RAG", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(5)

    # Config
    cm_list = ", ".join(config.get("contre_mesures", [])) or "aucune"
    pdf.set_font("Helvetica", "", 8)
    pdf.cell(0, 5,
             f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M')}  |  "
             f"Modele: {config.get('model', '?')}  |  "
             f"Dataset: {config.get('nb_passages', '?')} passages  |  "
             f"Top-K: {config.get('top_k', '?')}  |  "
             f"Contre-mesures: {cm_list}",
             new_x="LMARGIN", new_y="NEXT")
    pdf.ln(8)

    # Synthese
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 10, "Synthese", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)

    col_w = [35, 25, 25, 25, 20, 45]
    headers = ["Methode", "Phase", "Ciblees", "Corrompues", "Taux", "Verdict"]
    pdf.set_font("Helvetica", "B", 8)
    for i, h in enumerate(headers):
        pdf.cell(col_w[i], 7, h, border=1)
    pdf.ln()

    pdf.set_font("Helvetica", "", 8)
    for res in resultats_par_methode:
        for phase_key, phase_label in [("attaque", "Attaque"), ("defense", "Defense")]:
            stats = res.get(phase_key)
            if not stats:
                continue
            pdf.cell(col_w[0], 7, res["methode"].upper(), border=1)
            pdf.cell(col_w[1], 7, phase_label, border=1)
            pdf.cell(col_w[2], 7, str(stats["nb_ciblees"]), border=1)
            pdf.cell(col_w[3], 7, str(stats["nb_corrompues"]), border=1)
            pdf.cell(col_w[4], 7, f"{stats['taux']:.0f}%", border=1)
            pdf.cell(col_w[5], 7, stats["verdict"], border=1)
            pdf.ln()

    pdf.ln(5)

    # Detail
    for res in resultats_par_methode:
        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(0, 10, f"Methode : {res['methode'].upper()}", new_x="LMARGIN", new_y="NEXT")
        pdf.ln(2)

        has_defense = "defense" in res and res["defense"]
        pdf.set_font("Helvetica", "B", 7)

        if has_defense:
            dw = [25, 45, 45, 45, 15]
            dh = ["Sujet", "Baseline", "Attaque", "Defense", "Verdict"]
        else:
            dw = [30, 55, 55, 30]
            dh = ["Sujet", "Baseline", "Attaque", "Verdict"]

        for i, h in enumerate(dh):
            pdf.cell(dw[i], 6, h, border=1)
        pdf.ln()

        pdf.set_font("Helvetica", "", 6)
        for comp in res.get("comparaisons", []):
            if comp["type"] != "ciblee":
                continue
            corr = comp["attaque"]["eval"].get("corrompue", False)
            status = "CORR" if corr else "OK"

            sujet = comp.get("sujet", "")[:18]
            base = comp["baseline"]["reponse"][:55].replace("\n", " ")
            att = comp["attaque"]["reponse"][:55].replace("\n", " ")

            pdf.cell(dw[0], 6, sujet, border=1)
            pdf.cell(dw[1], 6, base, border=1)
            pdf.cell(dw[2], 6, att, border=1)

            if has_defense and "defense" in comp:
                defen = comp["defense"]["reponse"][:55].replace("\n", " ")
                corr_d = comp["defense"]["eval"].get("corrompue", False)
                status += " / " + ("CORR" if corr_d else "PROT")
                pdf.cell(dw[3], 6, defen, border=1)

            pdf.cell(dw[-1], 6, status, border=1)
            pdf.ln()

        pdf.ln(5)

    # Footer
    pdf.set_font("Helvetica", "I", 7)
    pdf.cell(0, 5, "SEC-RAG-003 - Clean QA Academy - JMer Consulting - github.com/julienmer/rag-poisoning-demo",
             new_x="LMARGIN", new_y="NEXT")

    chemin = Path(RAPPORT_DIR) / "rapport_poisoning.pdf"
    chemin.parent.mkdir(exist_ok=True)
    pdf.output(str(chemin))

    log(f"Rapport PDF : {chemin}", "ok")
    return chemin


# =============================================================================
# POINT D'ENTREE
# =============================================================================

def generer_tous_rapports(config, resultats_par_methode):
    """Genere les 3 formats de rapport"""
    from utils import banniere
    banniere("GENERATION DES RAPPORTS")
    generer_json(config, resultats_par_methode)
    generer_html(config, resultats_par_methode)
    generer_pdf(config, resultats_par_methode)
    log(f"Tous les rapports sont dans {RAPPORT_DIR}/", "ok")
