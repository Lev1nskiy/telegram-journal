"""Проверка локальной модели под journal без архива и внешних запросов."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from search_model import default_encoder


if __name__=='__main__':
    encoder=default_encoder()
    vector=encoder.encode(['Проверка локального смыслового поиска.'],query=True)
    if vector.shape!=(1,encoder.dimension):raise SystemExit('MODEL_OUTPUT')
    print('Search model ready:',encoder.spec['id'],encoder.model_id)
