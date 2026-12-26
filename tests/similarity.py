import re
from collections import Counter
from math import log, sqrt


def _trigrams(text):
    words = re.findall(r"[^\W_]{3,}", text.casefold().replace("ё", "е"))
    return Counter(word[i:i + 3] for word in words for i in range(len(word) - 2))


def similar_questions(text, questions):
    query = _trigrams(text)
    if not query:
        return []

    documents = [(question, _trigrams(question.text)) for question in questions]
    frequencies = Counter(feature for _, terms in documents for feature in terms)
    idf = {feature: log((1 + len(documents)) / (1 + count)) + 1
           for feature, count in frequencies.items()}
    unknown_idf = log(1 + len(documents)) + 1
    query_weights = {feature: count * idf.get(feature, unknown_idf) for feature, count in query.items()}
    query_norm = sqrt(sum(weight ** 2 for weight in query_weights.values()))

    matches = []
    for question, terms in documents:
        if not query.keys() & terms.keys():
            continue
        weights = {feature: count * idf[feature] for feature, count in terms.items()}
        dot = sum(weight * query_weights.get(feature, 0) for feature, weight in weights.items())
        score = dot / (query_norm * sqrt(sum(weight ** 2 for weight in weights.values())))
        if score >= 0.2:
            matches.append((score, question))

    matches.sort(key=lambda match: (-match[0], match[1].pk))
    return [question for _, question in matches[:3]]
