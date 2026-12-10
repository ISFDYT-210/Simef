"""
Una materia no se repite dentro de la misma carrera y año: mismo nombre sin
importar acentos, mayúsculas ni espacios de más. En otra carrera o en otro año
puede haber una materia con el mismo nombre.
"""
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import TestCase

from inscripcionFinales.models import Carrera, Materia
from inscripcionFinales.tests.test_views import crear_usuario


class MateriasUnicasTest(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.directivo = crear_usuario('dir_materias@test.com', 'Directivo', 'Directiva', 20000003)
        cls.profesor = crear_usuario('prof_materias@test.com', 'Profesor', 'Profe', 20000004)
        cls.mate = Carrera.objects.create(nombre_carrera='Profesorado de Matemática')
        cls.sistemas = Carrera.objects.create(nombre_carrera='Tecnicatura en Sistemas')
        cls.algebra = Materia.objects.create(nombre_materia='Álgebra I', carrera=cls.mate, anio=1,
                                             profesor=cls.profesor)

    def setUp(self):
        self.client.force_login(self.directivo)

    def alta(self, nombre, carrera, anio=1):
        return self.client.post('/altaMateria/', {
            'nombre_materia': nombre, 'carrera': carrera.pk, 'profesor': self.profesor.pk,
            'anio': anio, 'dia': 'Lunes', 'Horario': '12:00',
        })

    def test_alta_repetida_en_la_misma_carrera_y_anio_avisa_y_no_crea(self):
        respuesta = self.alta('  algebra   i ', self.mate)
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'Ya existe')
        self.assertEqual(Materia.objects.filter(carrera=self.mate).count(), 1)

    def test_el_mismo_nombre_en_otra_carrera_o_en_otro_anio_se_puede(self):
        self.assertRedirects(self.alta('Álgebra I', self.sistemas), '/exito-alta-materia/',
                             fetch_redirect_response=False)
        self.assertRedirects(self.alta('Álgebra I', self.mate, anio=2), '/exito-alta-materia/',
                             fetch_redirect_response=False)
        self.assertEqual(Materia.objects.filter(nombre_materia='Álgebra I').count(), 3)

    def test_una_materia_dada_de_baja_tambien_cuenta(self):
        Materia.objects.filter(pk=self.algebra.pk).update(activo=False)
        self.assertContains(self.alta('Álgebra I', self.mate), 'Ya existe')

    def test_editar_no_choca_consigo_misma_pero_si_con_otra(self):
        geometria = Materia.objects.create(nombre_materia='Geometría', carrera=self.mate, anio=1)
        datos = {'nombre_materia': 'Álgebra I', 'carrera': self.mate.pk, 'profesor': self.profesor.pk,
                 'anio': 1, 'dia': 'Lunes', 'Horario': '12:00'}
        self.assertEqual(self.client.post(f'/editar_materia/{self.algebra.pk}/', datos).status_code, 302)
        respuesta = self.client.post(f'/editar_materia/{geometria.pk}/', datos)
        self.assertContains(respuesta, 'Ya existe')
        geometria.refresh_from_db()
        self.assertEqual(geometria.nombre_materia, 'Geometría')

    def test_la_carga_masiva_saltea_la_repetida_y_crea_la_de_otro_anio(self):
        csv = ('Nombre materia,Carrera,Año\n'
               'ALGEBRA I,Profesorado de Matemática,1\n'
               'Álgebra I,Profesorado de Matemática,2\n')
        self.client.post('/alta_masiva_materia/', {
            'csv_file': SimpleUploadedFile('m.csv', csv.encode('utf-8'), content_type='text/csv')})
        self.assertEqual(sorted(Materia.objects.filter(carrera=self.mate).values_list('anio', flat=True)), [1, 2])

    def test_la_base_tambien_lo_impide(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Materia.objects.create(nombre_materia='ÁLGEBRA I', carrera=self.mate, anio=1)
