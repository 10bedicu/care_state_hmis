#!/usr/bin/env python

"""The setup script."""

from setuptools import find_packages, setup

with open("README.md") as readme_file:
    readme = readme_file.read()

with open("HISTORY.rst") as history_file:
    history = history_file.read()

requirements = [
    "django",
    "djangorestframework",
    "django-environ",
]

test_requirements = []

setup(
    author="Open Healthcare Network",
    author_email="info@ohc.network",
    python_requires=">=3.6",
    classifiers=[
        "Development Status :: 2 - Pre-Alpha",
        "Intended Audience :: Developers",
        "License :: OSI Approved :: MIT License",
        "Natural Language :: English",
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.6",
        "Programming Language :: Python :: 3.7",
        "Programming Language :: Python :: 3.8",
    ],
    description="Nothing Much",
    install_requires=requirements,
    license="MIT license",
    long_description=readme + "\n\n" + history,
    include_package_data=True,
    keywords="care_state_hmis",
    name="care_state_hmis",
    packages=find_packages(
        include=[
            "invoice_auto_balance",
            "invoice_auto_balance.*",
            "patient_demographics",
            "patient_demographics.*",
            "patient_identifier_yearly_reset",
            "patient_identifier_yearly_reset.*",
            "encounter_hospital_identifier",
            "encounter_hospital_identifier.*",
            "encounter_access_authorization",
            "encounter_access_authorization.*",
            "appointment_invoice_payment",
            "appointment_invoice_payment.*",
            "encounter_identifiers",
            "encounter_identifiers.*",
            "encounter_auto_complete",
            "encounter_auto_complete.*",
            "questionnaire_actions",
            "questionnaire_actions.*",
        ]
    ),
    test_suite="tests",
    tests_require=test_requirements,
    url="https://github.com/10bedicu/care_state_hmis",
    version="0.3.0",
    zip_safe=False,
)
