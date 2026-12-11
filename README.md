<div align="center">

# MediMatchPro

### AI-Powered Medical Platform

[![MIT License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![React](https://img.shields.io/badge/React-18-61DAFB?logo=react)](https://reactjs.org/)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.8-3178C6?logo=typescript)](https://www.typescriptlang.org/)
[![Express](https://img.shields.io/badge/Express-4.21-000000?logo=express)](https://expressjs.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-15-4169E1?logo=postgresql)](https://www.postgresql.org/)

A full-stack medical platform featuring **AI-powered symptom analysis** using Naive Bayes classification, intelligent doctor-patient matching, and comprehensive appointment management.

</div>

---

## Features

### AI Symptom Checker
- **Bernoulli Naive Bayes** classifier trained on the Kaggle disease-prediction dataset (4,920 rows, of which only 304 are unique; see [Data Leakage Finding](#data-leakage-finding))
- Analyzes 152 symptoms across 41 diseases
- Confidence scoring with entropy-based uncertainty quantification (thresholds not yet calibrated)

### Smart Doctor Matching
- Specialty-aware ranking based on detected symptoms
- Multi-factor scoring that follows a hand-written disease→specialty mapping
- Multi-factor scoring: symptom relevance, expertise, experience, ratings

### Patient Portal
- AI-powered symptom analysis with real-time results
- Book appointments with matched specialists
- View and manage health records
- Track appointment history

### Doctor Dashboard
- Manage schedule and availability
- View patient records and history
- Profile and settings management

### Admin Panel
- System-wide dashboard with analytics
- Manage doctors, patients, and specialties

---

## Tech Stack

| Layer | Technology |
|-------|------------|
| **Frontend** | React 18, Vite 5, Tailwind CSS, TanStack Query, wouter |
| **Backend** | Express.js, TypeScript, Passport.js (session auth) |
| **Database** | PostgreSQL 15, Drizzle ORM |
| **AI/ML** | Naive Bayes (Bernoulli model), custom implementation |
| **UI** | Radix UI, Lucide Icons, Recharts |
| **DevOps** | Docker, Docker Compose |

---

## Quick Start

### Prerequisites
- [Node.js](https://nodejs.org/) 18+
- [Docker](https://www.docker.com/) (recommended) or local PostgreSQL

### Option 1: Docker (Recommended)

```bash
# Clone the repository
git clone https://github.com/yourusername/medinew.git
cd medinew

# Install dependencies
npm install

# Start PostgreSQL via Docker
docker-compose up -d

# Set up database and seed data
cp env.example .env
npm run db:setup

# Start development server
npm run dev
```

Open [http://localhost:5003](http://localhost:5003)

### Option 2: Local PostgreSQL

```bash
# Make sure PostgreSQL is running on port 5432

# Create database
psql -U postgres -c "CREATE DATABASE medimatchpro;"

# Configure environment
cp env.example .env
# Edit .env with your PostgreSQL credentials

# Setup and seed
npm run db:setup

# Start server
npm run dev
```

---

## Demo Credentials

| Role | Email | Password |
|------|-------|----------|
| Admin | admin@medimatch.com | admin123 |
| Doctor | pradeep.bajracharya@example.com | doctor123 |
| Patient | *(register via UI)* | — |

---

## Project Structure

```
medinew/
├── client/                 # React frontend
│   └── src/
│       ├── components/     # Reusable UI components
│       ├── pages/          # Route pages (patient, doctor, admin)
│       ├── lib/            # Auth, API client, utilities
│       └── hooks/          # Custom React hooks
├── server/                 # Express backend
│   ├── routes.ts           # API endpoints
│   ├── auth.ts             # Passport.js authentication
│   ├── storage.ts          # Database operations
│   ├── naiveBayes.ts       # AI classifier implementation
│   ├── specialtyMapping.ts # Disease-to-specialty mapping
│   └── seed.ts             # Database seeding
├── shared/                 # Shared types & schema
│   └── schema.ts           # Drizzle ORM schema (12 tables)
├── data/                   # Training & testing datasets
│   ├── Training.csv        # 4,920 medical records
│   └── Testing.csv         # 42 test cases
└── docker-compose.yml      # PostgreSQL container
```

---

## Data Leakage Finding

Earlier versions of this README reported **97.6% test accuracy** and **100% 5-fold cross-validation accuracy** for the disease classifier. **Those numbers are not valid measures of generalisation and have been withdrawn.** A duplicate audit of the Kaggle dataset shows why:

| Finding | Value |
|---------|-------|
| Rows in `data/Training.csv` | 4,920 |
| Unique rows (symptom vector + disease) | **304** (93.8% of rows are duplicates) |
| Copies per unique row | 6 to 90 |
| Diseases | 41, with 5 to 10 unique symptom patterns each |
| Rows in `data/Testing.csv` | 42 |
| Test rows that appear verbatim in the training set | **41 / 42** |

- **Test accuracy (97.6%)** came almost entirely from lookups of rows the model had already seen. The only test row that is absent from the training data (a *Fungal infection* case, 5 symptoms away from its nearest training row) was also the only misclassification.
- **Cross-validation accuracy (100%)** is inflated in the same way: copies of each unique row land in both the training and validation folds.

Reproduce the audit with the standard library only (no install needed):

```bash
python research/src/audit_kaggle.py
python research/src/audit_kaggle.py --json research/results/audit_kaggle.json   # full per-disease breakdown
```

### Leakage-free re-evaluation

`research/src/reeval.py` keeps each distinct row once, giving 305 rows. It runs stratified 5-fold cross-validation repeated with 5 seeds, so no row appears in both training and test. It also scores each test row with only part of its symptoms kept. The table shows top-1 accuracy as the mean over seeds; full tables with 95% confidence intervals are in [`research/README.md`](research/README.md).

| Model | All symptoms | 75% kept | 50% kept | 25% kept |
|-------|-------------|----------|----------|----------|
| Majority class | 3.3% | 3.3% | 3.3% | 3.3% |
| Bernoulli Naive Bayes (the app's model) | 97.2% | 91.5% | 78.6% | 28.8% |
| Logistic regression | 100% | 98.8% | 91.0% | 44.0% |
| Gradient boosting (`min_samples_leaf=5`) | 68.3% | 51.4% | 31.0% | 14.7% |
| Gradient boosting (`min_samples_leaf=1`) | 75.9% | 62.0% | 47.6% | 29.2% |

- **Accuracy stays high after deduplication because the benchmark is too easy.** 91% of test rows differ from a training row of the same disease by just one symptom.
- **The symptom-dropout curve is the meaningful result.** Accuracy falls sharply when patients report only some of their symptoms, which is the realistic case. Logistic regression degrades more slowly than Naive Bayes.
- **Gradient boosting fits this tiny dataset poorly**, with only about 4–8 training rows per disease in each fold. Relaxing `min_samples_leaf` from 5 to 1 helps only partly: top-1 accuracy rises from 68.3% to 75.9%, still far below Naive Bayes and logistic regression.
- **With only about 7 unique rows per disease, every estimate has wide error bars.** The confidence intervals resample rows within each disease. They don't account for variation in how many rows each disease has, and the majority-class baseline's intervals have zero width.

Next steps in `research/`: probability calibration and abstention (referring uncertain cases to a general doctor), then a larger and more realistic dataset.

---

## Result Analysis

### 1. AI Disease Classification Results

The original test-set, cross-validation, confidence-distribution and per-disease tables were computed on the leaked splits described above and have been removed. See [Leakage-free re-evaluation](#leakage-free-re-evaluation) for the current results.

---

### 2. Doctor Specialty Matching Results

Doctor ranking is a system component and has no independent accuracy figure yet. The earlier top-1/top-3 specialty-match numbers were removed because they were scored against the hand-written disease→specialty mapping in `server/specialtyMapping.ts`, which the ranking itself uses to boost doctors, so the evaluation was circular.

#### 2.1 Optimization Techniques Applied

| Technique | Description |
|-----------|-------------|
| **Relevance Multiplier** | +30% boost for primary specialty, +10% for secondary |
| **Specialty-Specific Expertise** | Rheumatology for joint/muscle, Endocrinology for thyroid |
| **Multi-Factor Scoring** | Symptom (30%) + Expertise (20%) + Experience (15%) + Rating (15%) + Availability (10%) + Location (10%) |

#### 2.2 Example: Arthritis (Expected: Rheumatology)

| Rank | Specialty | Score | Symptom Matches |
|------|-----------|-------|-----------------|
| 1 | **Rheumatology** | 85.4 | 8/12 |
| 2 | Orthopedics | 72.1 | 7/12 |
| 3 | Internal Medicine | 65.8 | 6/12 |

---

### 3. Unit Testing Results

#### 3.1 Test Suite Summary

| Test Suite | Tests | Passed | Failed | Coverage |
|------------|-------|--------|--------|----------|
| NaiveBayesClassifier | 12 | 12 | 0 | 100% |
| SpecialtyMapping | 13 | 13 | 0 | 100% |
| API Routes | 10 | 10 | 0 | 100% |
| **Total** | **35** | **35** | **0** | **100%** |

#### 3.2 Naive Bayes Unit Tests

| Test Case | Input | Expected | Result |
|-----------|-------|----------|--------|
| Flu prediction | [fever, cough] | Flu | PASS |
| Allergy prediction | [sneezing, itchy eyes] | Allergy | PASS |
| Chicken pox prediction | [rash, blisters] | Chicken pox | PASS |
| Food Poisoning prediction | [nausea, vomiting] | Food Poisoning | PASS |
| Confidence > 0 | [fever] | confidence > 0 | PASS |
| Top candidates returned | [fever] | length > 0 | PASS |
| Empty input handling | [] | valid string | PASS |
| Confidence category | [fever, cough] | high/medium/low | PASS |
| isReady before training | — | false | PASS |
| isReady after training | — | true | PASS |
| Retrain stability | — | no throw | PASS |
| Normalized entropy | [fever, cough] | 0-1 range | PASS |

#### 3.3 API Route Tests

| Endpoint | Method | Test | Result |
|----------|--------|------|--------|
| `/api/symptoms` | GET | Returns 200 with array | PASS |
| `/api/doctors` | GET | Returns 200 with array | PASS |
| `/api/doctors/:id` | GET | Returns 404 for invalid | PASS |
| `/api/hospitals` | GET | Returns 200 with array | PASS |
| `/api/doctors/:id/availability` | GET | Returns grouped by day | PASS |
| `/api/ai-recommendations` | POST | Returns 401 unauthenticated | PASS |
| `/api/appointments` | GET | Returns 401 unauthenticated | PASS |
| `/api/patient-profile` | GET | Returns 401 unauthenticated | PASS |
| `/api/doctor-profile` | GET | Returns 401 unauthenticated | PASS |
| `/api/admin/users` | GET | Returns 401 unauthenticated | PASS |

---

### 4. Database Statistics

| Entity | Count |
|--------|-------|
| Doctors | 28 |
| Specialties | 20 |
| Symptoms | 152 |
| Doctor-Symptom Links | 1,965 |
| Users | 29 (26 doctors + 1 admin + 2 patients) |
| Diseases Supported | 41 |
| Training Records | 4,920 |
| Test Records | 42 |

---

### 5. System Performance

| Metric | Value |
|--------|-------|
| Average AI Response Time | < 50ms |
| Database Query Time | < 10ms |
| Page Load Time | < 2s |
| API Response Time | < 100ms |

---

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/login` | User authentication |
| POST | `/api/register` | Patient registration |
| GET | `/api/auth/me` | Get current user |
| POST | `/api/ai-recommendations` | AI symptom analysis |
| GET | `/api/doctors` | List all doctors |
| GET | `/api/doctors/:id` | Get doctor details |
| POST | `/api/appointments` | Book appointment |
| GET | `/api/patients/:id/records` | Get health records |
| PUT | `/api/doctors/:id/profile` | Update doctor profile |
| GET | `/api/admin/dashboard` | Admin analytics |

---

## Scripts

```bash
npm run dev              # Start development server
npm run build            # Build for production
npm run start            # Run production server

# AI Evaluation
npm run eval             # Evaluate classifier accuracy
npm run cross-validate   # Run 5-fold cross-validation
npm run eval-doctors     # Evaluate doctor matching

# Database
npm run db:setup         # Push schema + seed data
npm run db:push          # Push schema changes
npm run db:studio        # Open Drizzle Studio

# Docker
npm run docker:up        # Start PostgreSQL container
npm run docker:down      # Stop PostgreSQL container
```

---

## Environment Variables

```env
# Database
DATABASE_URL=postgresql://medimatch:medimatch123@localhost:5432/medimatchpro

# Server
NODE_ENV=development
PORT=5003
SESSION_SECRET=your-session-secret-here
```

---

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

---

<div align="center">

**Built with AI-powered healthcare in mind**

</div>
