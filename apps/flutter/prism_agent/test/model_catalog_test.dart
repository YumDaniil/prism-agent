import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/model_catalog.dart';

void main() {
  test('parses the core catalog, trims ids and drops duplicates', () {
    final snapshot = ModelCatalogSnapshot.fromJson(<String, dynamic>{
      'model': ' test/model-a ',
      'model_label': 'Model A',
      'provider': 'test',
      'reasoning_level': ' high ',
      'models': <dynamic>[
        <String, dynamic>{'id': ' model-a ', 'label': 'Model A'},
        <String, dynamic>{'id': 'model-b'},
        <String, dynamic>{'id': 'model-a', 'label': 'dup'},
        <String, dynamic>{'label': 'no id'},
      ],
      'model_count': 2,
    });

    expect(snapshot.model, 'test/model-a');
    expect(snapshot.modelLabel, 'Model A');
    expect(snapshot.provider, 'test');
    expect(snapshot.reasoningLevel, 'high');
    expect(snapshot.modelCount, 2);
    expect(snapshot.models.map((option) => option.id), <String>[
      'model-a',
      'model-b',
    ]);
    expect(snapshot.models.first.label, 'Model A');
    expect(snapshot.models[1].label, 'model-b');
    expect(snapshot.models.first.provider, 'test');
  });

  test('an empty catalog is a real zero, not an invented count', () {
    final snapshot = ModelCatalogSnapshot.fromJson(<String, dynamic>{
      'model': 'test/model-a',
      'provider': 'test',
      'models': <dynamic>[],
      'model_count': 0,
    });

    expect(snapshot.models, isEmpty);
    expect(snapshot.modelCount, 0);
  });

  test('an older payload without models keeps the count unknown', () {
    final snapshot = ModelCatalogSnapshot.fromJson(<String, dynamic>{
      'model': 'test/model-a',
      'provider': 'test',
    });

    expect(snapshot.models, isEmpty);
    expect(snapshot.modelCount, isNull);
    expect(snapshot.modelLabel, 'test/model-a');
  });

  test('missing model and label yield null instead of a placeholder', () {
    final snapshot = ModelCatalogSnapshot.fromJson(<String, dynamic>{});
    expect(snapshot.model, isNull);
    expect(snapshot.modelLabel, isNull);
    expect(snapshot.provider, isNull);
    expect(snapshot.reasoningLevel, isNull);
  });
}
