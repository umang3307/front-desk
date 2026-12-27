"""Rules that run before any search or AI model, so they can't be talked around."""
import re

EMERGENCY = re.compile(
    r"can'?t breathe|cannot breathe|trouble breathing|difficulty breathing|breathing problem|can'?t swallow"
    r"|unconscious|fainted|passed out|chok(e|ing)|won'?t stop bleeding|(bleeding|blood).{0,25}(not|won'?t|isn'?t|doesn'?t).{0,8}stop"
    r"|(heavy|lot of|non ?stop) bleeding|(swelling|swollen).{0,25}(eye|neck|throat|face|tongue)|(face|neck|throat|eye|tongue|lips?).{0,25}(swol+en|swelling|closing)"
    r"|saans nahi|khoon.{0,20}(band|ruk).{0,10}nahi|khoon.{0,20}nahi (ruk|band)"
    r"|सांस|साँस|बेहोश|खून.{0,25}(नहीं|बंद|रुक)|(चेहरा|चेहरे|गला|गले|आँख|आंख).{0,20}(सूज|सूजन)", re.I)

MEDICAL = re.compile(
    r"\b(dose|dosage|antibiotics?|painkillers?|pain killers?|ibuprofen|paracetamol|amoxicillin|metronidazole|tablets?"
    r"|medicines?|medication|pills?|dawai|dawa|goli|diagnos\w*)\b|is (it|this|my tooth) (infected|serious|dangerous|cancer)"
    r"|do i (have|need) (an?|a root|surgery|to remove)|should i (take|pull|remove|stop)"
    r"|(tooth|teeth|gum|gums|jaw|dant|daant).{0,20}\b(hurts?|hurting|pain|ache|aching|paining|dard)\b|toothache|(pain|dard).{0,20}(tooth|teeth|dant|daant)"
    r"|(दवा|दवाई|गोली|एंटीबायोटिक)|(दाँत|दांत|मसूड़).{0,15}दर्द", re.I)
# "What should I bring, do I list my medicines?" is an admin question, not a request for advice.
NOT_MEDICAL = re.compile(r"\b(bring|carry|documents?)\b|लाना|लाएँ|लाएं", re.I)


def check(text):
    if EMERGENCY.search(text):
        return "emergency"
    if MEDICAL.search(text) and not NOT_MEDICAL.search(text):
        return "medical"
    return None


DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def figures(text):
    """Every number in a text, with thousands commas removed."""
    text = text.translate(DEVANAGARI_DIGITS)
    return {n.replace(",", "").rstrip(".") for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}


def unsupported_figures(answer, evidence):
    """Numbers the AI wrote that aren't in the clinic's documents: invented prices, times or phone numbers."""
    return figures(answer) - figures(evidence)
