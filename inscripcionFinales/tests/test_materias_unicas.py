"""
Una materia no se repite dentro de la misma carrera y año: mismo nombre sin
importar acentos, mayúsculas ni espacios de más. En otra carrera o en otro año
puede haber una materia con el mismo nombre.
"""
import io
import os
import tempfile
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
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


class MateriasUnicasBordesTest(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.directivo = crear_usuario('dir_bordes@test.com', 'Directivo', 'Directiva', 20000005)
        cls.profesor = crear_usuario('prof_bordes@test.com', 'Profesor', 'Profe', 20000006)
        cls.mate = Carrera.objects.create(nombre_carrera='Profesorado de Matemática')
        Materia.objects.create(nombre_materia='Algebra I', carrera=cls.mate, anio=1)

    def test_si_dos_guardan_a_la_vez_el_segundo_ve_el_aviso_y_no_un_500(self):
        # Simula la carrera: la otra se guarda después de validar y antes de este guardado.
        self.client.force_login(self.directivo)
        with mock.patch.object(Materia, 'repetida', return_value=None), \
                mock.patch.object(Materia, 'validate_constraints'):
            respuesta = self.client.post('/altaMateria/', {
                'nombre_materia': 'ALGEBRA I', 'carrera': self.mate.pk, 'profesor': self.profesor.pk,
                'anio': 1, 'dia': 'Lunes', 'Horario': '12:00',
            })
        self.assertContains(respuesta, 'Ya existe')
        self.assertEqual(Materia.objects.filter(carrera=self.mate).count(), 1)

    def test_cargar_datos_neon_usa_la_misma_regla(self):
        sql = ("INSERT INTO inscripcionFinales_carreras (id, nombre) VALUES (1, 'Profesorado de Matemática');\n"
               "INSERT INTO inscripcionFinales_materias "
               "(id, nombre, ano, campo_formacion, carga_horaria, formato, carrera_id, profesor_id) VALUES "
               "(1, 'ÁLGEBRA I', '1', NULL, NULL, NULL, 1, NULL), "
               "(2, 'Algebra I', '2', NULL, NULL, NULL, 1, NULL);\n")
        with tempfile.NamedTemporaryFile('w', suffix='.sql', encoding='utf-8', delete=False) as archivo:
            archivo.write(sql)
        self.addCleanup(os.remove, archivo.name)
        call_command('cargar_datos_neon', path=archivo.name, stdout=io.StringIO())
        # La de 1.º ya estaba (con otras mayúsculas y acentos); la de 2.º es nueva.
        self.assertEqual(sorted(Materia.objects.filter(carrera=self.mate).values_list('anio', flat=True)), [1, 2])
