import re
from schemas import Bullet, Fact

# Intentionally conservative: these are screening rules, not proof of entailment.
SKILLS = ['Python','SQL','Java','JavaScript','TypeScript','Kubernetes','Docker','Spark','Airflow','Temporal','AWS','GCP','Azure','PyTorch','TensorFlow','MongoDB','FastAPI','React','Terraform','Kafka','Redis','PostgreSQL','Tableau','Excel','C++','Go','R','LLM','OCR','Git','Linux','Snowflake','Databricks','Hadoop','Scala','Rust','CI/CD','pandas','scikit-learn','Looker','dbt','Plotly','Power BI','NumPy','Jupyter','BigQuery','Redshift']
ALIASES = {'k8s':'kubernetes','postgres':'postgresql','apache spark':'spark','amazon web services':'aws','google cloud platform':'gcp'}
def normalize(t):
    t=t.casefold()
    for a,b in ALIASES.items(): t=re.sub(r'(?<!\w)'+re.escape(a)+r'(?!\w)',b,t)
    return t

def skills(t):
    t=normalize(t)
    return {s for s in SKILLS if re.search(r'(?<![\w+])'+re.escape(s.lower())+r'(?![\w+])',t)}

def positive_skills(t):
    """Conservative literal negation screening; the semantic critic still checks scope.

    A technology mentioned only in an explicit denial is not evidence of using it.
    This is intentionally not a full natural-language negation parser.
    """
    out=set()
    for clause in re.split(r'[.;!\n]|\b(?:but|however)\b',normalize(t)):
        for skill in skills(clause):
            for m in re.finditer(r'(?<![\w+])'+re.escape(skill.casefold())+r'(?![\w+])',clause):
                prefix=clause[max(0,m.start()-100):m.start()]
                neg=re.search(r'\b(?:never|without|no experience (?:in|with)|not familiar with|(?:did|do|does|have|has|had) not|no)\b(?!\s+only\b)[^.!;]*$',prefix)
                if not neg: out.add(skill); break
    return out

def numbers(t):
    # Keep percent and magnitude markers; don't allow 40 -> 40% or 2 -> 2M.
    # "1.2 million" and "1.2M" are the same number; "40 percent" and "40%" too.
    t=re.sub(r'(\d)\s*(?:million|mn)\b',r'\1M',t,flags=re.I); t=re.sub(r'(\d)\s*(?:billion|bn)\b',r'\1B',t,flags=re.I)
    t=re.sub(r'(\d)\s*thousand\b',r'\1K',t,flags=re.I); t=re.sub(r'(\d)\s*percent\b',r'\1%',t,flags=re.I)
    return {re.sub(r'\s|,','',m).lower() for m in re.findall(r'(?<!\w)\d[\d,]*(?:\.\d+)?(?:\s*(?:%|[kKmMbBxX](?!\w)))?',t)}

def check(b: Bullet, facts: list[Fact]):
    bank={f.id:f for f in facts}; issues=[]
    if not b.text.strip(): issues.append('Empty proposed bullet.')
    if not b.sources or any(s not in bank for s in b.sources): return issues+['Missing or invalid evidence ID.']
    if b.original_id not in bank or bank[b.original_id].origin!='resume': return issues+['Invalid original resume item.']
    target=bank[b.original_id]
    if any(bank[s].experience.casefold()!=target.experience.casefold() for s in b.sources): issues.append('Evidence belongs to a different experience.')
    if b.original_id not in b.sources: issues.append('Original item must be cited.')
    evidence='\n'.join(bank[s].quote for s in b.sources)
    if extra:=(skills(b.text)-skills(evidence)) | (positive_skills(b.text)-positive_skills(evidence)): issues.append('Unsupported skill tokens: '+', '.join(sorted(extra)))
    if extra:=numbers(b.text)-numbers(evidence): issues.append('Unsupported numbers: '+', '.join(sorted(extra)))
    return issues
