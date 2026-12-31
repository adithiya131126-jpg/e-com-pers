pipeline {
    agent any

    triggers {
        githubPush()
    }

    options {
        disableConcurrentBuilds()
    }

    environment {
        DEPLOY_ROOT = '/opt/streetlane'
    }

    stages {

        stage('Sync Production Files') {
            steps {
                sh '''
                    set -euo pipefail

                    rsync -rl \
                        --exclude='.git/' \
                        --exclude='node_modules/' \
                        --exclude='.venv/' \
                        --exclude='__pycache__/' \
                        --exclude='.env.production' \
                        --exclude='deploy/certs/' \
                        --exclude='deploy/letsencrypt/' \
                        --exclude='deploy/certbot-webroot/' \
                        --exclude='backups/' \
                        ./ "$DEPLOY_ROOT"/

                    cd "$DEPLOY_ROOT"
                    echo "Production files synchronized."
                '''
            }
        }

        stage('Validate Configuration') {
            steps {
                sh '''
                    set -euo pipefail
                    cd "$DEPLOY_ROOT"

                    docker compose version

                    docker compose \
                        --env-file .env.production \
                        -f docker-compose.production.yml \
                        config --quiet

                    echo "Production configuration valid."
                '''
            }
        }

        stage('Build and Deploy') {
            steps {
                sh '''
                    set -euo pipefail
                    cd "$DEPLOY_ROOT"

                    bash deploy/scripts/deploy.sh "build-${BUILD_NUMBER}"
                '''
            }
        }

        stage('Verify Deployment') {
            steps {
                sh '''
                    set -euo pipefail
                    cd "$DEPLOY_ROOT"

                    docker compose \
                        --env-file .env.production \
                        -f docker-compose.production.yml \
                        ps

                    curl -fsS --retry 15 \
                        --retry-all-errors \
                        --retry-delay 3 \
                        --max-time 10 \
                        http://localhost/healthz

                    curl -fsS --retry 15 \
                        --retry-all-errors \
                        --retry-delay 3 \
                        --max-time 10 \
                        http://localhost/api/health

                    echo "StreetLane deployment successful!"
                '''
            }
        }
    }

    post {
        success {
            echo 'StreetLane deployment successful!'
        }

        failure {
            echo 'StreetLane deployment failed!'
            sh '''
                cd /opt/streetlane
                docker compose \
                    --env-file .env.production \
                    -f docker-compose.production.yml \
                    ps || true
            '''
        }
    }
}
