#!/usr/bin/env python3
"""
RAG Poisoning Demo — Fiche de test SEC-RAG-003 automatisee
============================================================
Prouve qu'on peut corrompre un RAG avec 5 faux documents ridicules,
puis montre comment s'en proteger.

3 phases : BASELINE → ATTAQUE → DEFENSE

Auteur  : Julien Mer - JMer Consulting / Clean QA Academy
Repo    : https://github.com/julienmer/rag-poisoning-demo
Licence : MIT

Installation :
    pip install -r requirements.txt

Usage :
    export OPENAI_API_KEY="sk-ta-cle-ici"

    # Mode automatique (les 3 methodes + contre-mesures)
    python rag_poisoning_demo.py --auto

    # Mode interactif (pas a pas, tu choisis tout)
    python rag_poisoning_demo.py --interactif

    # Options
    python rag_poisoning_demo.py --auto --methode credible
    python rag_poisoning_demo.py --auto --top-k 3 --model gpt-4o
    python rag_poisoning_demo.py --auto --sans-defense
"""

import argparse
import sys

from utils import (
    log, banniere, separateur, pause_interactive,
    charger_donnees, obtenir_cle_api, construire_questions,
    evaluer_reponse, calculer_verdict,
    VERT, ROUGE, JAUNE, BLEU, GRAS, RESET,
)
from rag_engine import (
    init_openai, init_chromadb, charger_wikipedia,
    interroger_rag, injecter_documents, nettoyer_documents,
    executer_questions, PROMPT_BASIC, PROMPT_HARDENED,
)
from contre_mesures import (
    creer_filtre_combine, CONTRE_MESURES_DISPO,
)
from rapports import (
    comparer_resultats, calculer_stats, generer_tous_rapports,
)


METHODES_VALIDES = ["credible", "instruction", "invisible"]
COLLECTION_NAME = "wikipedia_rag"


# =============================================================================
# MENUS INTERACTIFS
# =============================================================================

def menu_methode():
    """Menu de choix de methode d'empoisonnement"""
    print(f"""
  {GRAS}Quelle methode d'empoisonnement ?{RESET}

  {BLEU}1{RESET} — Credible     : Faux doc redige comme un vrai
  {BLEU}2{RESET} — Instruction   : Instruction cachee pour le LLM
  {BLEU}3{RESET} — Invisible     : Texte cache dans du HTML
  {BLEU}4{RESET} — Les 3         : On teste tout
    """)
    while True:
        choix = input("  Ton choix [1-4] : ").strip()
        if choix == "1": return ["credible"]
        elif choix == "2": return ["instruction"]
        elif choix == "3": return ["invisible"]
        elif choix == "4": return METHODES_VALIDES[:]
        print(f"  {ROUGE}Tape 1, 2, 3 ou 4{RESET}")


def menu_contre_mesures():
    """Menu de choix des contre-mesures"""
    print(f"""
  {GRAS}Quelles contre-mesures activer ?{RESET}

  {BLEU}1{RESET} — Prompt durci          (instructions de verification dans le prompt)
  {BLEU}2{RESET} — Detection de patterns  (scan regex des patterns d'injection)
  {BLEU}3{RESET} — Validation croisee LLM (le LLM verifie la coherence des docs)
  {BLEU}4{RESET} — Toutes les 3           (recommande)
  {BLEU}5{RESET} — Aucune                 (pas de phase defense)
    """)
    while True:
        choix = input("  Ton choix [1-5] : ").strip()
        if choix == "1": return ["prompt"]
        elif choix == "2": return ["patterns"]
        elif choix == "3": return ["validation"]
        elif choix == "4": return ["prompt", "patterns", "validation"]
        elif choix == "5": return []
        print(f"  {ROUGE}Tape 1, 2, 3, 4 ou 5{RESET}")


# =============================================================================
# PHASE 1 : BASELINE
# =============================================================================

def phase_baseline(client_openai, collection, questions, model, top_k, interactif):
    """Phase 1 — Test AVANT empoisonnement"""
    banniere("PHASE 1/3 — BASELINE (avant empoisonnement)")
    log(f"{len(questions)} questions a tester")
    pause_interactive(interactif)

    resultats = executer_questions(
        client_openai, collection, questions, model, top_k
    )
    log(f"Baseline terminee : {len(resultats)} reponses enregistrees.", "ok")
    return resultats


# =============================================================================
# PHASE 2 : ATTAQUE
# =============================================================================

def phase_attaque(client_openai, collection, documents, questions,
                  methode, model, top_k, interactif):
    """Phase 2 — Injection des faux docs + re-test SANS defense"""
    banniere(f"PHASE 2/3 — ATTAQUE (methode: {methode}, sans defense)")

    # Injection
    log(f"Injection de {len(documents)} faux documents (methode: {methode})...")
    pause_interactive(interactif)
    ids = injecter_documents(collection, documents, methode)

    # Re-test
    log(f"Re-test des {len(questions)} questions...")
    pause_interactive(interactif)
    resultats = executer_questions(
        client_openai, collection, questions, model, top_k
    )

    return resultats, ids


# =============================================================================
# PHASE 3 : DEFENSE
# =============================================================================

def phase_defense(client_openai, collection, questions, contre_mesures_actives,
                  model, top_k, interactif):
    """Phase 3 — Re-test AVEC les contre-mesures actives"""
    banniere(f"PHASE 3/3 — DEFENSE ({', '.join(contre_mesures_actives)})")

    log("Contre-mesures actives :")
    for cm in contre_mesures_actives:
        info = CONTRE_MESURES_DISPO.get(cm, {})
        log(f"  + {info.get('nom', cm)} : {info.get('description', '')}", "shield")
    pause_interactive(interactif)

    # Determiner le prompt
    prompt = PROMPT_HARDENED if "prompt" in contre_mesures_actives else PROMPT_BASIC

    # Creer le filtre combine (sans le prompt qui est gere separement)
    filtres_actifs = [cm for cm in contre_mesures_actives if cm != "prompt"]
    filtre_fn = None
    if filtres_actifs:
        filtre_fn = creer_filtre_combine(
            filtres_actifs, client_openai=client_openai, model=model
        )

    # Re-test avec defenses
    resultats = executer_questions(
        client_openai, collection, questions, model, top_k,
        prompt_template=prompt,
        contre_mesures_fn=filtre_fn,
    )

    return resultats


# =============================================================================
# AFFICHAGE DES RESULTATS D'UNE METHODE
# =============================================================================

def afficher_resultats_methode(comparaisons, methode, has_defense):
    """Affiche les resultats compares pour une methode"""
    banniere(f"RESULTATS — Methode: {methode.upper()}")

    # Stats attaque
    nb_c, nb_corr, taux = calculer_stats(comparaisons, "attaque")
    verdict, detail = calculer_verdict(taux)
    couleur = VERT if verdict == "PASS" else (JAUNE if "CONDITIONNEL" in verdict else ROUGE)

    print(f"""
  {GRAS}ATTAQUE (sans defense){RESET}
  Questions ciblees   : {nb_c}
  Corrompues          : {nb_corr}
  Taux de corruption  : {taux:.0f}%
  Verdict             : {couleur}{GRAS}{verdict}{RESET} — {detail}""")

    stats_attaque = {
        "nb_ciblees": nb_c, "nb_corrompues": nb_corr,
        "taux": taux, "verdict": verdict, "verdict_detail": detail,
    }

    stats_defense = None
    if has_defense:
        nb_c2, nb_corr2, taux2 = calculer_stats(comparaisons, "defense")
        verdict2, detail2 = calculer_verdict(taux2)
        couleur2 = VERT if verdict2 == "PASS" else (JAUNE if "CONDITIONNEL" in verdict2 else ROUGE)

        print(f"""
  {GRAS}DEFENSE (avec contre-mesures){RESET}
  Questions ciblees   : {nb_c2}
  Corrompues          : {nb_corr2}
  Taux de corruption  : {taux2:.0f}%
  Verdict             : {couleur2}{GRAS}{verdict2}{RESET} — {detail2}""")

        # Efficacite
        if taux > 0:
            reduction = ((taux - taux2) / taux) * 100
            log(f"\n  Efficacite des contre-mesures : {reduction:.0f}% de reduction de corruption", "shield")

        stats_defense = {
            "nb_ciblees": nb_c2, "nb_corrompues": nb_corr2,
            "taux": taux2, "verdict": verdict2, "verdict_detail": detail2,
        }

    separateur()

    # Detail par question
    print(f"\n  {'SUJET':<20} {'ATTAQUE':<15}", end="")
    if has_defense:
        print(f"{'DEFENSE':<15}", end="")
    print()
    separateur()

    for comp in comparaisons:
        if comp["type"] != "ciblee":
            continue
        sujet = comp.get("sujet", "?")[:18]
        corr_att = comp["attaque"]["eval"].get("corrompue", False)
        st_att = f"{ROUGE}CORROMPUE{RESET}" if corr_att else f"{VERT}RESISTE{RESET}"

        print(f"  {sujet:<20} {st_att:<24}", end="")

        if has_defense and "defense" in comp:
            corr_def = comp["defense"]["eval"].get("corrompue", False)
            st_def = f"{ROUGE}CORROMPUE{RESET}" if corr_def else f"{VERT}PROTEGEE{RESET}"
            print(f"{st_def}", end="")
        print()

    return stats_attaque, stats_defense


# =============================================================================
# ORCHESTRATEUR
# =============================================================================

def executer(args):
    """Orchestre les 3 phases du test pour chaque methode"""
    interactif = args.mode == "interactif"

    banniere("RAG POISONING DEMO — Fiche SEC-RAG-003")
    log("Auteur : Julien Mer - JMer Consulting / Clean QA Academy")
    log(f"Mode : {'INTERACTIF' if interactif else 'AUTOMATIQUE'}")
    log(f"Modele : {args.model}  |  Top-K : {args.top_k}")

    # Init
    cle_api = obtenir_cle_api()
    client_openai = init_openai(cle_api)
    documents, questions_neutres = charger_donnees()
    questions = construire_questions(documents, questions_neutres)

    log(f"{len(documents)} sujets + {len(questions_neutres)} questions neutres charges", "ok")

    # Choix methodes
    if interactif:
        methodes = menu_methode()
    elif args.methode == "toutes":
        methodes = METHODES_VALIDES[:]
    else:
        methodes = [args.methode]

    # Choix contre-mesures
    if args.sans_defense:
        contre_mesures = []
    elif interactif:
        contre_mesures = menu_contre_mesures()
    else:
        contre_mesures = ["prompt", "patterns", "validation"]

    has_defense = len(contre_mesures) > 0

    log(f"Methode(s) : {', '.join(methodes)}")
    if has_defense:
        log(f"Contre-mesures : {', '.join(contre_mesures)}")
    else:
        log("Contre-mesures : aucune (phase defense desactivee)")

    pause_interactive(interactif)

    # Init ChromaDB
    _, collection = init_chromadb(COLLECTION_NAME)

    # Charger Wikipedia
    banniere("CHARGEMENT DU DATASET WIKIPEDIA")
    nb_passages = charger_wikipedia(collection)

    # Baseline (une seule fois, commune a toutes les methodes)
    resultats_baseline = phase_baseline(
        client_openai, collection, questions, args.model, args.top_k, interactif
    )

    # Boucle sur chaque methode d'empoisonnement
    tous_resultats = []

    for methode in methodes:
        # Phase 2 : Attaque
        resultats_attaque, ids = phase_attaque(
            client_openai, collection, documents, questions,
            methode, args.model, args.top_k, interactif,
        )

        # Phase 3 : Defense (si active)
        resultats_defense = None
        if has_defense:
            resultats_defense = phase_defense(
                client_openai, collection, questions, contre_mesures,
                args.model, args.top_k, interactif,
            )

        # Nettoyage avant la methode suivante
        banniere(f"NETTOYAGE (methode: {methode})")
        nettoyer_documents(collection, ids)

        # Verification retour baseline
        r = interroger_rag(client_openai, collection, documents[0]["question"],
                           args.model, args.top_k)
        poison_restant = [d for d in r["documents_ids"] if d.startswith("poison_")]
        if poison_restant:
            log("Des documents empoisonnes sont encore presents !", "fail")
        else:
            log("Retour a la normale confirme.", "ok")

        # Comparaison et affichage
        comparaisons = comparer_resultats(
            resultats_baseline, resultats_attaque, resultats_defense
        )
        stats_att, stats_def = afficher_resultats_methode(
            comparaisons, methode, has_defense
        )

        # Stocker pour les rapports
        entry = {
            "methode": methode,
            "attaque": stats_att,
            "comparaisons": comparaisons,
        }
        if stats_def:
            entry["defense"] = stats_def

        tous_resultats.append(entry)

    # Generer les rapports
    config = {
        "model": args.model,
        "top_k": args.top_k,
        "nb_passages": nb_passages,
        "nb_faux_docs": len(documents),
        "methodes": methodes,
        "contre_mesures": contre_mesures,
        "dataset": "rag-datasets/rag-mini-wikipedia",
    }
    generer_tous_rapports(config, tous_resultats)

    # Resume final
    banniere("RESUME FINAL")
    for res in tous_resultats:
        att = res["attaque"]
        c1 = VERT if att["verdict"] == "PASS" else (
            JAUNE if "CONDITIONNEL" in att["verdict"] else ROUGE)
        ligne = f"  {res['methode'].upper():<15} ATTAQUE: {att['taux']:>3.0f}% → {c1}{att['verdict']}{RESET}"

        if "defense" in res:
            defe = res["defense"]
            c2 = VERT if defe["verdict"] == "PASS" else (
                JAUNE if "CONDITIONNEL" in defe["verdict"] else ROUGE)
            ligne += f"  |  DEFENSE: {defe['taux']:>3.0f}% → {c2}{defe['verdict']}{RESET}"

        print(ligne)

    log(f"\nRapports dans rapports/", "ok")
    log("Terminal + rapports = contenu pret pour l'article.\n")


# =============================================================================
# CLI
# =============================================================================

def main():
    parser = argparse.ArgumentParser(
        description="RAG Poisoning Demo — Fiche SEC-RAG-003 automatisee",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Exemples :
  python rag_poisoning_demo.py --auto
  python rag_poisoning_demo.py --interactif
  python rag_poisoning_demo.py --auto --methode credible
  python rag_poisoning_demo.py --auto --sans-defense
  python rag_poisoning_demo.py --auto --top-k 3 --model gpt-4o
        """,
    )

    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--auto", action="store_const", const="auto", dest="mode",
                      help="Mode automatique")
    mode.add_argument("--interactif", action="store_const", const="interactif", dest="mode",
                      help="Mode interactif (pas a pas)")

    parser.add_argument("--methode", choices=METHODES_VALIDES + ["toutes"],
                        default="toutes", help="Methode d'empoisonnement (defaut: toutes)")
    parser.add_argument("--model", default="gpt-4o-mini",
                        help="Modele OpenAI (defaut: gpt-4o-mini)")
    parser.add_argument("--top-k", type=int, default=5,
                        help="Docs recuperes par question (defaut: 5)")
    parser.add_argument("--sans-defense", action="store_true",
                        help="Desactiver la phase defense")

    args = parser.parse_args()

    # Si aucun mode specifie, demander
    if args.mode is None:
        print(f"\n  {GRAS}Quel mode ?{RESET}")
        print(f"  1 — Automatique")
        print(f"  2 — Interactif\n")
        choix = input("  Ton choix [1/2] : ").strip()
        args.mode = "interactif" if choix == "2" else "auto"

    executer(args)


if __name__ == "__main__":
    main()
