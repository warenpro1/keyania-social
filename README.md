# Publication automatique Keyania — Instagram + Facebook

Programmation et publication automatiques, sans abonnement et sans se
reconnecter a Meta Business Suite a chaque fois. Une seule configuration
de depart, puis le systeme tourne seul.

## Comment ca marche, en deux phrases

Facebook accepte de garder un post et de le publier lui-meme a l'heure
voulue : on lui confie le contenu a l'avance, et il part meme si rien ne
tourne ce jour-la. Instagram ne sait pas faire ca : un petit programme
gratuit heberge chez GitHub se reveille toutes les 15 minutes et publie
ce qui est du.

## Configuration de depart (une seule fois, ~30 minutes)

### 1. Preparer les comptes
- Le compte Instagram Keyania doit etre en **Professionnel** (Entreprise
  ou Createur), pas en compte personnel. L'API ne peut rien faire sur un
  compte personnel.
- Il doit etre **relie a la Page Facebook Keyania**.

### 2. Creer l'application Meta (gratuite)
1. Aller sur `developers.facebook.com/apps` → **Create app**.
2. Type : **Business**. Nom : `Keyania Publication`.
3. Ajouter le produit **Instagram** → *Instagram API setup with Facebook Login*.
4. Dans **App roles → Roles**, s'ajouter comme **Administrateur**.
   C'est cette etape qui evite la validation par Meta : l'app reste en
   mode developpement et cela suffit pour publier sur ses propres comptes.
5. Noter l'**App ID** et l'**App Secret** (Settings → Basic).

### 3. Fabriquer le jeton permanent
1. Ouvrir le **Graph API Explorer**, choisir l'app, demander les
   permissions : `pages_show_list`, `pages_manage_posts`,
   `pages_read_engagement`, `instagram_basic`, `instagram_content_publish`,
   `instagram_manage_insights`, `read_insights`.
   Les deux dernieres ne servent pas a publier : elles servent au rapport
   quotidien (portee, abonnes). Sans elles, la publication marche mais le
   rapport revient vide.
2. Generer un jeton utilisateur, puis l'echanger contre un jeton longue duree :
   `GET /oauth/access_token?grant_type=fb_exchange_token&client_id=APP_ID&client_secret=APP_SECRET&fb_exchange_token=LE_JETON`
3. Recuperer le jeton de la Page : `GET /me/accounts?access_token=LE_JETON_LONGUE_DUREE`
   → le champ `access_token` de la Page Keyania. **Celui-la n'expire pas.**
4. Recuperer l'identifiant Instagram :
   `GET /ID_DE_LA_PAGE?fields=instagram_business_account`
5. Verifier sur `developers.facebook.com/tools/debug/accesstoken` que
   **Expires** affiche bien *Never*.

### 4. Mettre en place le depot
1. Creer un depot GitHub **public** nomme `keyania-social`
   (public = hebergement gratuit des visuels + minutes illimitees ;
   les contenus y sont visibles avant publication, a accepter ou non).
2. Y deposer tous les fichiers de ce dossier.
3. Dans **Settings → Secrets and variables → Actions**, ajouter :
   - `META_PAGE_TOKEN` — le jeton de Page permanent
   - `FB_PAGE_ID` — l'identifiant de la Page Facebook
   - `IG_USER_ID` — l'identifiant du compte Instagram professionnel
4. Onglet **Actions** → *Publier Keyania* → **Run workflow** avec
   *Simulation* coche, pour verifier que tout repond sans rien publier.

## Changer de compte Meta

Le jeton est lie a la fois a une **Page**, a une **app developpeur** et au
**profil Facebook** qui l'a genere. Changer l'un des trois oblige a refaire
l'etape 3. Deux pieges, tous les deux silencieux :

**Un compte Instagram ne peut etre relie qu'a une seule Page a la fois.**
Si la Page change et que l'Instagram reste le meme, il faut le detacher de
l'ancienne Page et le rattacher a la nouvelle, sinon
`GET /ID_DE_LA_PAGE?fields=instagram_business_account` ne renvoie rien et
la publication Instagram s'arrete sans message clair.

**Les posts Facebook deja confies a Meta restent sur l'ancienne Page.**
Ils sont deposes a l'avance, parfois des jours avant : changer `FB_PAGE_ID`
ne les deplace pas. Il faut les supprimer sur l'ancienne Page (Meta Business
Suite → Planificateur) et vider leurs entrees `::facebook` de
`state/published.json` pour que le programme les redepose sur la nouvelle.

Ordre a respecter, pour ne rien abandonner en route :

1. Mettre `publier.yml` en pause (commenter les deux lignes `schedule:` /
   `cron:`). Sinon chaque passage echoue avec l'ancien acces, et un contenu
   est abandonne definitivement au bout de 3 echecs, soit 45 minutes.
2. Cote Meta : nouvelle app, Instagram rattache a la nouvelle Page, nouveau
   jeton de Page permanent (etape 3 ci-dessus).
3. Remplacer les trois secrets GitHub.
4. Lancer *Publier Keyania* en **Simulation** : le programme verifie les
   trois valeurs sans rien publier.
5. Vider les entrees `::facebook` encore en `scheduled` de
   `state/published.json`, puis relancer sans simulation pour que les posts
   se redeposent sur la nouvelle Page.
6. Retirer la pause de `publier.yml`.

## Usage au quotidien

Deposer les fichiers dans `media/`, ajouter une entree dans
`schedule.json` (voir `schedule.exemple.json`) :

| Champ | Role |
|---|---|
| `id` | Identifiant unique. C'est lui qui empeche les doublons. |
| `targets` | `["instagram"]`, `["facebook"]` ou les deux. Depuis le 21/12/2026, Keyania ne publie plus que sur Instagram : la Page Facebook est conservee car l'API Instagram exige un rattachement a une Page, mais elle ne recoit plus de publications. |
| `type` | `image`, `carousel`, `reel`, `story` ou `text`. |
| `media` | Noms des fichiers places dans `media/`. |
| `caption` | La legende, reprise telle quelle, jamais modifiee. |
| `scheduled_at` | `AAAA-MM-JJ HH:MM`, heure de Paris. |

## Garde-fous integres

- **Anti-doublon** : `state/published.json` garde la trace de chaque
  couple contenu + reseau. Un contenu deja traite n'est jamais rejoue,
  meme si le programme passe cent fois.
- **Verification** : apres chaque envoi, le programme redemande a Meta si
  la publication existe, et note le lien obtenu.
- **Erreurs** : trois tentatives maximum, puis abandon et inscription au
  journal `state/journal.md`.
- **Creneau manque** : un contenu Instagram en retard de plus de 6 heures
  n'est pas publie a contretemps ; il est signale.
- **Maintien actif** : GitHub coupe les taches planifiees apres 60 jours
  d'inactivite ; un second workflow les rallume deux fois par mois.

## Limites a connaitre

- Les **stories Facebook** ne sont pas programmables par l'API. Stories
  sur Instagram uniquement.
- Les heures Instagram ne sont pas a la minute pres : GitHub peut
  retarder un passage en periode de charge. Compter 0 a 30 minutes
  d'ecart. Les posts Facebook, eux, partent a l'heure exacte.
- Les images doivent etre en **JPEG**, les videos en **MP4**.
- Instagram limite a plusieurs dizaines de publications par 24 heures,
  tres au-dessus d'un usage normal.
- Le jeton n'expire pas, mais il est revoque si le mot de passe Facebook
  change ou si l'app est retiree. Il faut alors refaire l'etape 3.
