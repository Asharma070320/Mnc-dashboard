"""Skill vocabulary shared by resume parsing and job matching.

Each canonical skill lists the spellings that count as that skill. Matching is case-insensitive on
whole words/phrases (so "Java" is not found in "JavaScript", and "C++", "C#", ".NET" work).
Ambiguous short names are only matched in unambiguous forms: "Go" as "Golang"/"Go language",
"R" as "R programming"/"RStudio", "Spring" only as "Spring Boot"/"Spring Framework"/"Spring MVC".
"""

from __future__ import annotations

import re
from functools import lru_cache

SKILLS: dict[str, list[str]] = {
    # Programming languages
    "Python": ["python"], "Java": ["java", "core java", "j2ee", "java ee"], "JavaScript": ["javascript", "js", "ecmascript", "es6"],
    "TypeScript": ["typescript"], "C": ["c programming", "c language", "embedded c"], "C++": ["c++", "cpp"],
    "C#": ["c#", "c sharp"], "Go": ["golang", "go language", "go lang"], "Rust": ["rust lang", "rust programming", "rust"],
    "Kotlin": ["kotlin"], "Swift": ["swift ui", "swiftui", "swift programming", "ios swift"], "Scala": ["scala"],
    "Ruby": ["ruby", "ruby on rails", "rails"], "PHP": ["php", "laravel"], "Perl": ["perl"], "R": ["r programming", "rstudio", "r language"],
    "MATLAB": ["matlab"], "Shell Scripting": ["shell scripting", "bash", "unix shell", "shell script"], "PowerShell": ["powershell"],
    "COBOL": ["cobol"], "ABAP": ["abap"], "Groovy": ["groovy"], "Dart": ["dart"], "Solidity": ["solidity"],
    # Web and frameworks
    "React": ["react", "react.js", "reactjs", "react js"], "Angular": ["angular", "angularjs", "angular.js"],
    "Vue.js": ["vue", "vue.js", "vuejs"], "Next.js": ["next.js", "nextjs"], "Node.js": ["node.js", "nodejs", "node js"],
    "Express.js": ["express.js", "expressjs"], "HTML": ["html", "html5"], "CSS": ["css", "css3", "scss", "sass"],
    "Tailwind CSS": ["tailwind"], "Redux": ["redux"], "jQuery": ["jquery"], "Spring Boot": ["spring boot", "springboot"],
    "Spring Framework": ["spring framework", "spring mvc", "spring cloud", "spring security"], "Hibernate": ["hibernate", "jpa"],
    "Django": ["django"], "Flask": ["flask"], "FastAPI": ["fastapi"], ".NET": [".net", "dotnet", "asp.net", ".net core"],
    "Microservices": ["microservices", "micro services", "microservice"], "REST APIs": ["rest api", "rest apis", "restful", "rest services"],
    "GraphQL": ["graphql"], "gRPC": ["grpc"], "Android": ["android"], "iOS": ["ios development", "ios app", "ios"],
    "Flutter": ["flutter"], "React Native": ["react native"],
    # Data and AI
    "SQL": ["sql", "t-sql", "pl/sql", "plsql"], "MySQL": ["mysql"], "PostgreSQL": ["postgresql", "postgres"],
    "Oracle Database": ["oracle database", "oracle db", "oracle sql"], "SQL Server": ["sql server", "mssql", "ms sql"],
    "MongoDB": ["mongodb", "mongo db"], "Cassandra": ["cassandra"], "Redis": ["redis"], "Elasticsearch": ["elasticsearch", "elastic search", "opensearch"],
    "DynamoDB": ["dynamodb"], "Snowflake": ["snowflake"], "Databricks": ["databricks"], "BigQuery": ["bigquery"],
    "Redshift": ["redshift"], "Apache Spark": ["apache spark", "pyspark", "spark sql", "spark streaming", "spark"],
    "Hadoop": ["hadoop", "hdfs", "hive", "mapreduce"], "Kafka": ["kafka"], "Airflow": ["airflow"], "dbt": ["dbt"],
    "ETL": ["etl", "elt", "data pipelines", "data pipeline"], "Informatica": ["informatica"], "Talend": ["talend"],
    "Data Warehousing": ["data warehousing", "data warehouse"], "Data Modeling": ["data modeling", "data modelling"],
    "Pandas": ["pandas"], "NumPy": ["numpy"], "Machine Learning": ["machine learning", "ml models"],
    "Deep Learning": ["deep learning", "neural networks"], "NLP": ["nlp", "natural language processing"],
    "Computer Vision": ["computer vision", "opencv"], "Generative AI": ["generative ai", "genai", "gen ai"],
    "LLMs": ["llm", "llms", "large language models", "large language model"], "RAG": ["rag", "retrieval augmented generation", "retrieval-augmented generation"],
    "Prompt Engineering": ["prompt engineering"], "LangChain": ["langchain"], "TensorFlow": ["tensorflow"], "PyTorch": ["pytorch"],
    "scikit-learn": ["scikit-learn", "sklearn", "scikit learn"], "MLOps": ["mlops"], "Statistics": ["statistics", "statistical analysis"],
    "Power BI": ["power bi", "powerbi"], "Tableau": ["tableau"], "Qlik": ["qlik", "qlikview", "qlik sense"], "Looker": ["looker"],
    "Excel": ["advanced excel", "ms excel", "microsoft excel", "excel"], "Data Analysis": ["data analysis", "data analytics"],
    # Cloud and DevOps
    "AWS": ["aws", "amazon web services", "ec2", "s3", "lambda", "aws lambda"], "Azure": ["azure", "microsoft azure"],
    "GCP": ["gcp", "google cloud", "google cloud platform"], "Docker": ["docker", "containers"], "Kubernetes": ["kubernetes", "k8s", "aks", "eks", "gke", "openshift"],
    "Terraform": ["terraform"], "Ansible": ["ansible"], "Jenkins": ["jenkins"], "CI/CD": ["ci/cd", "ci cd", "continuous integration", "continuous delivery", "continuous deployment"],
    "Git": ["git", "github", "gitlab", "bitbucket"], "Linux": ["linux", "unix", "rhel", "ubuntu"], "DevOps": ["devops"],
    "SRE": ["sre", "site reliability"], "Prometheus": ["prometheus"], "Grafana": ["grafana"], "Splunk": ["splunk"],
    "Helm": ["helm"], "Azure DevOps": ["azure devops"], "Serverless": ["serverless"],
    # Testing
    "Selenium": ["selenium"], "Cypress": ["cypress"], "Playwright": ["playwright"], "Appium": ["appium"], "JUnit": ["junit"],
    "TestNG": ["testng"], "Pytest": ["pytest"], "Cucumber": ["cucumber", "bdd"], "Test Automation": ["test automation", "automation testing"],
    "Manual Testing": ["manual testing"], "Performance Testing": ["performance testing", "load testing", "jmeter", "loadrunner"],
    "API Testing": ["api testing", "postman", "rest assured"],
    # Security and networking
    "Cybersecurity": ["cybersecurity", "cyber security", "information security", "infosec"], "SIEM": ["siem"],
    "IAM": ["iam", "identity and access management", "okta", "sailpoint", "cyberark"], "Penetration Testing": ["penetration testing", "pen testing", "vapt"],
    "Network Security": ["network security", "firewall", "firewalls"], "Networking": ["networking", "tcp/ip", "routing", "switching", "ccna", "ccnp"],
    "SOC": ["soc analyst", "security operations"], "Cloud Security": ["cloud security"],
    # Enterprise platforms
    "SAP": ["sap"], "SAP FICO": ["sap fico", "sap fi", "sap co"], "SAP MM": ["sap mm"], "SAP SD": ["sap sd"], "SAP HANA": ["sap hana", "s/4hana", "s4hana", "s/4 hana"],
    "SAP BASIS": ["sap basis"], "Salesforce": ["salesforce", "sfdc", "apex", "lightning web components", "lwc"],
    "ServiceNow": ["servicenow"], "Workday": ["workday hcm", "workday integration", "workday"], "Oracle Fusion": ["oracle fusion", "oracle cloud erp", "oracle ebs", "oracle apps"],
    "Dynamics 365": ["dynamics 365", "d365", "dynamics crm"], "Pega": ["pega", "pegasystems"], "Guidewire": ["guidewire"],
    "Mainframe": ["mainframe", "jcl", "cics", "db2"], "UiPath": ["uipath"], "RPA": ["rpa", "robotic process automation", "automation anywhere", "blue prism"],
    "SharePoint": ["sharepoint"], "Power Apps": ["power apps", "powerapps", "power automate", "power platform"],
    # Practices and business
    "Agile": ["agile", "scrum", "kanban", "safe agile"], "Jira": ["jira", "confluence"], "Project Management": ["project management", "pmp", "prince2"],
    "Product Management": ["product management", "product owner"], "Business Analysis": ["business analysis", "business analyst", "requirements gathering"],
    "System Design": ["system design", "distributed systems", "high level design"], "Data Structures": ["data structures", "algorithms", "dsa"],
    "OOP": ["oop", "object oriented", "object-oriented", "design patterns"], "UI/UX Design": ["ui/ux", "ux design", "ui design", "user experience", "figma"],
    "ITIL": ["itil"], "Audit": ["audit", "internal audit", "statutory audit"], "Taxation": ["taxation", "direct tax", "indirect tax", "gst", "transfer pricing"],
    "Accounting": ["accounting", "accounts payable", "accounts receivable", "general ledger", "ifrs", "us gaap", "ind as"],
    "Financial Analysis": ["financial analysis", "fp&a", "financial modeling", "financial modelling"], "Risk Management": ["risk management", "risk assessment"],
    "Compliance": ["compliance", "regulatory compliance", "aml", "kyc"], "Consulting": ["consulting", "management consulting"],
    "Customer Support": ["customer support", "customer service", "technical support"], "Sales": ["sales", "business development", "presales", "pre-sales"],
    "Recruitment": ["recruitment", "talent acquisition"], "Supply Chain": ["supply chain", "procurement", "logistics"],
    "Embedded Systems": ["embedded systems", "embedded software", "firmware", "rtos"], "VLSI": ["vlsi", "verilog", "systemverilog", "asic", "fpga", "rtl design"],
    "Blockchain": ["blockchain"], "Communication": ["communication skills", "stakeholder management"],
}


# Broad skills that appear in many descriptions; they count less when matching a resume to a job.
GENERIC_SKILLS = {"Communication", "Compliance", "Sales", "Customer Support", "Consulting", "Excel", "Agile", "Jira",
                  "Data Analysis", "Project Management", "Supply Chain", "Statistics", "Linux", "Git", "OOP",
                  "Data Structures", "Networking", "Accounting", "Audit", "Risk Management", "Recruitment"}

_AMBIGUOUS = {"go", "r", "spring", "c", "swift"}  # only matched through their unambiguous aliases
_TOKEN_RE = re.compile(r"[a-z0-9.#+/&-]+")


@lru_cache(maxsize=1)
def _aliases() -> tuple[dict[str, str], dict[str, int]]:
    """alias -> skill, and first word -> longest alias (in words) starting with it."""
    alias_to_skill: dict[str, str] = {}
    for skill, aliases in SKILLS.items():
        for alias in {skill.lower(), *aliases}:
            key = " ".join(_tokens(alias))
            if key and key not in _AMBIGUOUS:
                alias_to_skill.setdefault(key, skill)
    starts: dict[str, int] = {}
    for alias in alias_to_skill:
        words = alias.split()
        starts[words[0]] = max(starts.get(words[0], 0), len(words))
    return alias_to_skill, starts


def _tokens(text: str) -> list[str]:
    out = []
    for token in _TOKEN_RE.findall(text.lower()):
        token = token.strip("-/&").rstrip(".")
        if token:
            out.append(token)
    return out


def extract_skills(*texts: str | None) -> list[str]:
    """Canonical skills mentioned in the texts, most-mentioned first (ties keep first-seen order).

    Text is split into words (keeping symbols such as "c++", "c#", ".net", "ci/cd" intact) and the
    longest known phrase starting at each word wins, so "spring boot" is one skill and "javascript"
    never contains "java".
    """
    alias_to_skill, starts = _aliases()
    counts: dict[str, int] = {}
    for text in texts:
        if not text:
            continue
        words = _tokens(text)
        i = 0
        while i < len(words):
            longest = starts.get(words[i])
            if longest is None:
                i += 1
                continue
            for size in range(min(longest, len(words) - i), 0, -1):
                skill = alias_to_skill.get(" ".join(words[i:i + size]))
                if skill:
                    counts[skill] = counts.get(skill, 0) + 1
                    i += size
                    break
            else:
                i += 1
    return sorted(counts, key=lambda s: -counts[s])


ALL_SKILLS = sorted(SKILLS, key=str.lower)
