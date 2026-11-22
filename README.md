# piRNA-CNN — GitHub and Render deployment package

FastAPI + vanilla JavaScript application for sequence-based prioritization of putative human piRNA candidates. The trained CPU model and all required model metadata are included in `model/`.

## What is included

- `app/main.py`: FastAPI backend and PyTorch inference.
- `app/static/`: browser interface (HTML, CSS, JavaScript).
- `model/`: trained `model.pt`, model configuration, metadata, and decision threshold. Keep these files together.
- `render.yaml`: Render Blueprint for deployment from a GitHub repository.
- `.github/workflows/tests.yml`: run the API/model smoke tests automatically on pushes and pull requests. Render deploys only after GitHub checks pass.
- `.python-version`: Python version selected for the hosted service.

## Verified model details

The supplied model artifact loads successfully with PyTorch 2.10.0 CPU. The included configuration sets the valid input length to **24–32 nucleotides**, alphabet `A/T/C/G`, and classification threshold **0.46**. The interface and API use CPU inference. The service accepts up to 1,000 sequences per request, 2 MiB per uploaded FASTA file, and 100,000 characters of pasted input by default.

The output score is a model ranking signal conditional on the training distribution. It is **not** a biological posterior probability and does not experimentally confirm that a sequence is a piRNA.

## 1. Test locally (Windows)

Install Python 3.12 (recommended for matching the hosted runtime). Open Command Prompt in the extracted project folder and run:

```bat
py -3.12 -m venv .venv
.venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Then open `http://127.0.0.1:8000`. The existing `run_local.bat` is also available; it uses the Python launcher default (`py -3`).

Check `http://127.0.0.1:8000/api/health`. A working result should contain `"status":"ok"` and `"model_loaded":true`. The interactive API documentation is at `http://127.0.0.1:8000/docs`.

## 2. Create a GitHub repository and push this project

1. Sign in to GitHub and create a new repository, for example `pirna-cnn-webapp`.
2. Choose **Private** if you do not want the source code and model weights publicly downloadable. Render can deploy from a private repository after you authorize access. The deployed website itself will still be public unless you add application-level access control.
3. Create the repository **without** initializing it with a README, license, or `.gitignore` (this project already contains those files).
4. Extract this ZIP. Open Command Prompt in the extracted project root—the folder containing `app`, `model`, `requirements.txt`, and `render.yaml`—and run the following commands, replacing the URL with your repository URL:

```bash
git init
git add .
git status
git commit -m "Prepare piRNA-CNN web app for deployment"
git branch -M main
git remote add origin https://github.com/YOUR_GITHUB_USERNAME/pirna-cnn-webapp.git
git push -u origin main
```

Before committing, check `git status` and confirm that `model/model.pt` and all three model metadata files are included, and that `.venv`, `__pycache__`, and local results are excluded. The supplied model file is about 105 KB, so it is comfortably below GitHub's 100 MiB per-file limit for normal Git objects.

For later changes, use:

```bash
git add .
git commit -m "Describe your change"
git push
```

## 3. Deploy from GitHub to Render

GitHub stores the source repository; it does not run this Python/PyTorch backend as a GitHub Pages site. Use Render as the web host and connect it to GitHub for automatic deployments.

1. Sign in to Render.
2. Choose **New → Blueprint** (or create a Web Service and connect the repository).
3. Authorize Render to access the repository you just pushed.
4. Select the `pirna-cnn-webapp` repository and deploy the Blueprint. Render reads `render.yaml` from the repository root.
5. Confirm that the service uses the Python runtime and that the build command is `pip install --upgrade pip && pip install -r requirements.txt`. The start command must bind to `0.0.0.0` and Render's `$PORT`; both are already configured in `render.yaml`.
6. Wait for the first deployment to complete. Open the generated `https://<service-name>.onrender.com` address.
7. Test the home page and then open `/api/health`. Confirm `model_loaded` is `true`. Submit a short FASTA with sequences between 24 and 32 nt and download the CSV results.

The Blueprint selects Render's free web-service plan for a first deployment. Render free web services can spin down after 15 minutes without traffic and may take about a minute to wake on the next request. They currently have 512 MB RAM; local import of this app and model used approximately 268 MB RSS in the test environment, but memory use varies by platform and workload. If Render reports an out-of-memory event or the service is too slow, change the service to a paid instance with more memory in Render's settings.

The Blueprint uses `autoDeployTrigger: checksPass`: after GitHub Actions reports the tests as passing, Render automatically deploys the latest commit. You do not need to upload the files to Render manually after the initial setup.

## 4. Deployment troubleshooting

- **`model_missing` / health-check failure:** confirm that `model/model.pt`, `model/config.json`, `model/model_metadata.json`, and `model/threshold.txt` were committed and are at the repository root under `model/`.
- **`Could not load model artifact`:** inspect Render deploy logs. Do not rename the architecture keys, change model dimensions, or replace the checkpoint with a different model without updating and validating the inference code.
- **Build cannot find `torch==2.10.0`:** verify that the build is using Python 3.12.11 and that the CPU wheel index in `requirements.txt` has not been removed.
- **`Application failed to bind to a port`:** keep the Render start command exactly in the form `uvicorn app.main:app --host 0.0.0.0 --port $PORT`. Do not use `127.0.0.1` on Render.
- **Cold start:** expected on the free Render plan after inactivity; it is not necessarily an application crash.

## Scientific manuscript citation displayed in the app

**Mohebbi A, Mostaghimi T, Yasaghi M, Tahamtan A, Hassanpour M, Sana Askari F.** Using Convolutional Neural Network for Sequence-Based Prioritization of Human piRNA Candidates. **Manuscript under review.**

**Short title:** Deep Learning for piRNA Prioritization.

The manuscript is marked as under review. No journal, publication year, volume, pages, or DOI has been invented or added. Update the citation only when the publication details become available.

### Author affiliations

1. Health Technology Development Center, Golestan University of Medical Sciences, Gorgan, Iran.
2. Vista Aria Rena Gene Inc., Golestan University of Medical Sciences, Gorgan, Iran.
3. Student Research Committee, School of Medicine, Iran University of Medical Sciences, Tehran, Iran.
4. Department of Virology, School of Medicine, Iran University of Medical Sciences, Tehran, Iran.
5. Department of Microbiology, School of Medicine, Golestan University of Medical Sciences, Gorgan, Iran.

**Correspondence:** Fatemeh Sana Askari, Health Technology Development Center, Golestan University of Medical Sciences, Gorgan, Iran; F.Sana.Askari@gmail.com; Tel: +98 936 991 5940.

## Important public-deployment note

The app currently has no login, user accounts, or API-key protection. Anyone who can access the public Render URL can submit sequence data and use the prediction endpoint, subject to the built-in request limits. Submitted sequences are processed in memory and are not intentionally written to an application database or results file; the hosting platform may process operational logs. Do not deploy confidential or personally identifiable sequence data until the institution's data-governance and privacy requirements have been reviewed.

The repository does not include a software license. Do not add an open-source license unless the rights holder has approved it.
