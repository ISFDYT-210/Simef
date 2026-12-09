import csv
import logging

from . import correlativas
from django.shortcuts import render
from django.http import HttpResponse
from django import forms
from django.db.models import Q
from django.forms import DateInput
from django.contrib.auth.forms import SetPasswordForm, UserCreationForm
from django.core.validators import RegexValidator
#from django.forms import ModelForm, CustomPasswordChangeForm
from .models import *
from django.utils.crypto import get_random_string
from django.utils import timezone

logger = logging.getLogger(__name__)

validador= RegexValidator(r'^[0-9]*$','Solo se permiten números')

class institutoForms(forms.ModelForm):
      nombre_instituto = forms.CharField(max_length=30)
      email = forms.CharField(max_length=20)
      class Meta:
            model = Instituto
            fields = (
            'nombre_instituto',
            'email_instituto',
            'direccion',
            'localidad',
            'ciudad',
            )


class carreraForm(forms.ModelForm):
      nombre_carrera = forms.CharField( max_length=100)
      num_resolucion = forms.CharField(max_length=100, required=False)
      class Meta:
        model = Carrera
        fields =(
          'nombre_carrera',
          'num_resolucion',
          'duracion_carrera',
          'instituto',

        )

class usuarios_materiaForm(forms.ModelForm):
      nombre_materia = forms.CharField( max_length=100)
      # Filtrar solo profesores para el campo profesor
      profesor = forms.ModelChoiceField(
          queryset=Usuario.objects.filter(rol='Profesor'),
          empty_label="Seleccione un profesor",
          required=False
      )
      
      class Meta:
        model = Materia
        fields =(
          'nombre_materia',
          'carrera',
          'profesor'
        )

class materiaCorrelativaForm(forms.ModelForm):
      nombre_materiaCorrelativa = forms.CharField( max_length=100)
      class Meta:
        model = MateriaCorrelativa
        fields =(
          'materia',
          'materia_correlativa'
        )

# forms.py
from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.utils.crypto import get_random_string
from django.core.mail import send_mail
from django.conf import settings
from django.template.loader import render_to_string
from django.utils.html import strip_tags

def _roles(permitidos):
    """Las opciones de ROL_CHOICES que quien gestiona puede asignar."""
    return [(rol, etiqueta) for rol, etiqueta in Usuario.ROL_CHOICES if rol in permitidos]


class registri_user_form(UserCreationForm):
    email = forms.EmailField(required=False, label="Email")
    dni = forms.CharField(max_length=15, required=True, validators=[validador], label="DNI")
    
    password1 = None
    password2 = None
    
    # Campos básicos
    username = forms.CharField(max_length=150, required=False, label="Nombre de Usuario")
    nombre_completo = forms.CharField(max_length=100, required=True, label="Nombre Completo")
    fecha_nac = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={'type': 'date'}),
        label="Fecha de nacimiento"
    )
    
    # Datos de ubicación
    direccion = forms.CharField(max_length=200, required=False, label="Dirección")
    localidad = forms.CharField(max_length=100, required=False, label="Localidad")
    ciudad = forms.CharField(max_length=100, required=False, label="Ciudad")
    nacionalidad = forms.CharField(max_length=100, required=False, initial='Argentina', label="Nacionalidad")
    
    # Teléfonos
    telefono_1 = forms.CharField(
        max_length=10,
        validators=[validador_telefono],
        required=False,
        label="Teléfono"
    )
    telefono_2 = forms.CharField(
        max_length=10,
        validators=[validador_telefono],
        required=False,
        label="Celular"
    )
    
    # Estado civil y sexo usando los choices correctos
    estado_civil = forms.ChoiceField(
        choices=ESTADO_CIVIL_CHOICES,
        required=False,
        label="Estado civil"
    )
    
    sexo = forms.ChoiceField(
        choices=SEXO_CHOICES,
        required=False,
        label="Sexo"
    )
    
    # Campos específicos por rol
    carrera = forms.ModelChoiceField(
        queryset=Carrera.objects.all(),
        empty_label="Seleccione una carrera",
        required=False
    )
    especialidad = forms.CharField(max_length=100, required=False)
    cargo = forms.CharField(max_length=100, required=False)
    area = forms.CharField(max_length=100, required=False)

    # Contraseña opcional: si se deja vacía, se genera una aleatoria distinta
    # para esta cuenta (ver generar_password_aleatoria en models.py).
    password = forms.CharField(
        required=False,
        widget=forms.PasswordInput(render_value=True, attrs={
            'class': 'form-control',
            'style': 'width:100%; padding:6px; box-sizing:border-box;',
            'placeholder': 'Dejar vacío para generar una automáticamente'
        }),
        label="Contraseña",
        help_text="Opcional. Si la dejás vacía, se genera una contraseña aleatoria para esta cuenta."
    )

    class Meta:
        model = Usuario
        fields = [
            'username', 'email', 'nombre_completo', 'dni', 'fecha_nac',
            'direccion', 'localidad', 'ciudad', 'nacionalidad',
            'telefono_1', 'telefono_2', 'estado_civil', 'sexo',
            'rol', 'carrera', 'especialidad', 'cargo', 'area'
        ]

    def __init__(self, *args, roles_permitidos=None, **kwargs):
        super().__init__(*args, **kwargs)
        # Contraseña aleatoria antes del primer login, salvo que el admin elija otra
        self.password_generado = generar_password_aleatoria()
        # Solo se dan de alta cuentas de los roles que gestiona quien las crea
        if roles_permitidos is not None:
            self.fields['rol'].choices = _roles(roles_permitidos)

        # Estilo del selector de rol (para que se vea la caja)
        if 'rol' in self.fields:
            self.fields['rol'].widget.attrs.update({
                'class': 'form-control',
                'style': 'width:100%; padding:6px; box-sizing:border-box;'
            })

    def clean(self):
        cleaned_data = super().clean()
        # Si el admin escribió una contraseña, se usa esa; si no, la autogenerada
        password_elegido = cleaned_data.get('password')
        if password_elegido:
            self.password_generado = password_elegido
        # NO tocamos password1/password2 (no existen en este form)
        return cleaned_data

    def clean_email(self):
        # El email es opcional y el campo del modelo es null=True (no solo
        # blank=True) para que varias cuentas sin email no choquen contra el
        # unique: '' sí chocaría, None no.
        return self.cleaned_data.get('email') or None

    def _post_clean(self):
        # Evitamos la validación de password1/password2 de UserCreationForm,
        # porque este formulario usa un solo campo 'password'.
        super(forms.ModelForm, self)._post_clean()

    def enviar_credenciales_email(self, usuario, password):
        """Envía las credenciales por email al usuario registrado"""
        try:
            # Contexto para el template del email
            contexto = {
                'usuario': usuario,
                'email': usuario.email,
                'password': password,
                'nombre_completo': usuario.nombre_completo or usuario.username,
                'rol': usuario.get_rol_display() if hasattr(usuario, 'get_rol_display') else usuario.rol,
            }
            
            # Si tienes el template HTML, úsalo
            try:
                html_message = render_to_string('emails/credenciales_usuario.html', contexto)
                plain_message = strip_tags(html_message)
            except:
                # Fallback a mensaje simple si no tienes el template
                plain_message = f"""
Bienvenido/a {contexto['nombre_completo']}!

Tus credenciales de acceso al Sistema Educativo son:

📧 Email: {contexto['email']}
🔑 Contraseña: {contexto['password']}
👤 Rol: {contexto['rol']}

Por favor guarda esta información en un lugar seguro.

Saludos,
Sistema Educativo
                """.strip()
                html_message = None
            
            # Enviar email
            send_mail(
                subject='Credenciales de Acceso - Sistema Educativo',
                message=plain_message,
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[usuario.email],
                html_message=html_message,
                fail_silently=False,
            )
            
            logger.info('Credenciales enviadas por email a la cuenta %s', usuario.pk)
            return True

        except Exception:
            # Nunca registrar la contraseña ni el email: los logs del servidor
            # los ve cualquiera con acceso al panel. La contraseña ya se le
            # mostró a quien dio de alta la cuenta.
            logger.exception('No se pudo enviar el email de credenciales a la cuenta %s', usuario.pk)
            return False

    def save(self, commit=True):
        # Creamos el Usuario directamente, sin el save() de UserCreationForm
        # (que espera password1/password2, campos que este formulario no tiene).
        usuario = forms.ModelForm.save(self, commit=False)
        usuario.set_password(self.password_generado)

        usuario.username = self.cleaned_data.get('username', '')
        usuario.fecha_nac = self.cleaned_data.get('fecha_nac')
        usuario.direccion = self.cleaned_data.get('direccion', '')
        usuario.localidad = self.cleaned_data.get('localidad', '')
        usuario.ciudad = self.cleaned_data.get('ciudad', '')
        usuario.nacionalidad = self.cleaned_data.get('nacionalidad', '')
        usuario.telefono_1 = self.cleaned_data.get('telefono_1') or None
        usuario.telefono_2 = self.cleaned_data.get('telefono_2') or None
        usuario.estado_civil = self.cleaned_data.get('estado_civil', '')
        usuario.sexo = self.cleaned_data.get('sexo', '')

        if commit:
            usuario.save()
            if self.cleaned_data.get('carrera'):
                usuario.carrera.set([self.cleaned_data['carrera']])
            if usuario.email:
                self.enviar_credenciales_email(usuario, self.password_generado)

        return usuario


class profile_students_form(forms.ModelForm):
    class Meta:
        model = Usuario
        fields = (
            'username',
            'nombre_completo',
            'fecha_nac',
            'dni',
            'email',
            'direccion',
            'localidad',
            'ciudad',
            'nacionalidad',
            'telefono_1',
            'telefono_2',
            'estado_civil',
            'sexo',
        )

    # El DNI es el identificador de login: no se puede modificar una vez
    # creada la cuenta. disabled=True hace que Django ignore lo que venga en
    # el POST y use siempre el valor actual de la instancia.
    dni = forms.CharField(max_length=15, disabled=True, required=True, label="DNI",
                           help_text="No se puede modificar.")
    email = forms.EmailField(required=False, label="Email")
    telefono_1 = forms.CharField(max_length=10, validators=[validador_telefono], required=False)
    telefono_2 = forms.CharField(max_length=10, validators=[validador_telefono], required=False)

    def clean_email(self):
        # Opcional: '' chocaría contra el unique del modelo (el campo es
        # null=True justamente para permitir varias cuentas sin email).
        return self.cleaned_data.get('email') or None

    def __init__(self, *args, roles_permitidos=(), **kwargs):
        super().__init__(*args, **kwargs)
        # Sin roles permitidos (perfil propio, o quien no gestiona usuarios) no hay campo rol
        if roles_permitidos:
            self.fields['rol'] = forms.ChoiceField(choices=_roles(roles_permitidos), label='Rol')
            if self.instance and self.instance.pk:
                self.initial['rol'] = self.instance.rol


class mesa_form(forms.ModelForm):
  class Meta:
    model = MesaFinal
    fields = (
      'materia',
      'llamado'
    )
    
class edit_profile_form(forms.ModelForm):   
  class Meta:
    model = Usuario
    fields = (
      'username',
      'email',
      'nombre_completo',
      'fecha_nac',
      'dni',
      'direccion',
      'localidad',
      'ciudad',
      'nacionalidad',
      'telefono_1',
      'telefono_2',
      'estado_civil',
      'sexo',
      

    )

############################################################
class MateriaForm(forms.ModelForm):

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Solo profesores de alta (#270). Si el profesor actual está dado de
        # baja, se lo sigue ofreciendo para que editar otro dato de la materia
        # no obligue a cambiarlo.
        profesores = Q(rol='Profesor', is_active=True)
        if self.instance.profesor_id:
            profesores |= Q(pk=self.instance.profesor_id)
        self.fields['profesor'].queryset = Usuario.objects.filter(profesores).order_by('nombre_completo')
    
    class Meta:
        model = Materia
        fields = ['nombre_materia', 'carrera', 'profesor', 'anio', 'Horario','inscripcionAbierta']

    # Filtrar solo usuarios con rol de profesor
    profesor = forms.ModelChoiceField(
        queryset=Usuario.objects.filter(rol='Profesor').order_by('nombre_completo'),
        empty_label="Seleccione un profesor",
        widget=forms.Select(attrs={'class': 'form-control'}),
        label='Profesor'
    )
    
    class Meta:
        model = Materia
        fields = ['nombre_materia', 'carrera', 'profesor', 'anio', 'dia', 'Horario', 'inscripcionAbierta']
        widgets = {
           'nombre_materia': forms.TextInput(attrs={'class':'form-control'}),
           'carrera': forms.Select(attrs={'class':'form-control'}),
           'anio': forms.Select(attrs={'class':'form-control'}),
           'dia': forms.Select(attrs={'class':'form-control'}),
           'Horario': forms.Select(attrs={'class':'form-control'}),
           'inscripcionAbierta': forms.CheckboxInput(attrs={'class':'form-check-input'})
        }
        labels = {
           'nombre_materia': 'Nombre materia',
           'carrera': 'Carrera',
           'profesor': 'Profesor',
           'anio': 'Año', 
           'dia': 'Día',
           'Horario': 'Horario',
           'inscripcionAbierta': 'Inscripción abierta',
        }

class MateriaConFiltroSelect(forms.Select):
    """
    Select de materias que agrega data-carrera/data-anio a cada <option>.
    Permite que el filtro visual de carrera/año en alta_mesa_final.html
    muestre u oculte opciones en el cliente sin volver a consultar la DB.
    """
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.materias_info = {}

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        option = super().create_option(name, value, label, selected, index, subindex, attrs)
        clave = value.value if hasattr(value, 'value') else value
        info = self.materias_info.get(clave)
        if info:
            option['attrs']['data-carrera'] = info[0] or ''
            option['attrs']['data-anio'] = info[1]
        return option


class MesaFinalForm(forms.ModelForm):
    class Meta:
        model = MesaFinal
        fields = ['materia', 'llamado', 'aula', 'sede', 'inscripcionAbierta']
        widgets = {
            'llamado': forms.DateTimeInput(
                attrs={
                    'type': 'datetime-local',
                    'class': 'form-control'
                },
                format='%Y-%m-%dT%H:%M'
            ),
            'aula': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej: Aula 3'}),
            'sede': forms.Select(attrs={'class': 'form-control'}),
            'inscripcionAbierta': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'materia': MateriaConFiltroSelect(attrs={'class': 'form-control'})
        }
        labels = {
            'materia': 'Materia',
            'llamado': 'Fecha y Hora del Llamado',
            'aula': 'Aula',
            'sede': 'Sede',
            'inscripcionAbierta': 'Inscripción Abierta'
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Configurar el campo llamado para usar datetime-local
        self.fields['llamado'].input_formats = ['%Y-%m-%dT%H:%M', '%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M']

        # Solo materias de alta (#270); al editar, también la de esta mesa
        materias = Q(activo=True)
        if self.instance.materia_id:
            materias |= Q(pk=self.instance.materia_id)
        self.fields['materia'].queryset = Materia.objects.filter(materias)

        # Una sola query para poblar el data-carrera/data-anio de cada <option> (evita N+1)
        self.fields['materia'].widget.materias_info = {
            id_: (carrera_id, anio)
            for id_, carrera_id, anio in Materia.objects.values_list('id', 'carrera_id', 'anio')
        }

        # Hacer que la materia sea de solo lectura en edición
        if self.instance and self.instance.pk:
            self.fields['materia'].disabled = True

    def clean(self):
        cleaned_data = super().clean()
        materia = cleaned_data.get('materia')
        llamado = cleaned_data.get('llamado')
        aula = cleaned_data.get('aula')

        if materia and llamado:
            ya_existe = MesaFinal.objects.de_alta().filter(materia=materia, llamado=llamado) \
                .exclude(pk=self.instance.pk).exists()
            if ya_existe:
                self.add_error('llamado', 'Ya existe una mesa de esta materia en ese mismo día y horario.')

        if aula and llamado:
            # Toda mesa dura MesaFinal.DURACION (misma para todas, no hay hora
            # de fin en la base): dos mesas de `aula` se superponen si sus
            # llamados quedan a menos de esa duración de distancia uno del
            # otro, sea cual sea la materia.
            ocupada = MesaFinal.objects.de_alta().filter(
                aula=aula, vigente=True,
                llamado__gt=llamado - MesaFinal.DURACION,
                llamado__lt=llamado + MesaFinal.DURACION,
            ).exclude(pk=self.instance.pk).exists()
            if ocupada:
                self.add_error('aula', 'El aula seleccionada ya se encuentra ocupada en ese horario.')

        return cleaned_data

class InscripcionFinalForm(forms.ModelForm):
    class Meta:
        model = InscripcionFinal
        fields = ['usuario', 'llamado']
        widgets = {
            'usuario': forms.Select(attrs={'class': 'form-control'}),
            'llamado': forms.Select(attrs={'class': 'form-control'})
        }
        labels = {
            'usuario': 'Estudiante',
            'llamado': 'Mesa Final'
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Solo estudiantes de alta (#270)
        self.fields['usuario'].queryset = Usuario.obtener_estudiantes()
        self.fields['usuario'].empty_label = "Seleccione un estudiante"

        # Mesas con inscripción abierta y vigentes, de alta y de materias de alta
        mesas = Q(activo=True, inscripcionAbierta=True, vigente=True, materia__activo=True)
        if self.instance.pk:
            # Editar es pasar la inscripción a otra mesa de la misma materia
            # (#278): el estudiante no cambia, y se ofrecen la mesa actual y
            # las otras de esa materia.
            self.fields['usuario'].disabled = True
            self.fields['usuario'].queryset = Usuario.objects.filter(pk=self.instance.usuario_id)
            mesas = Q(pk=self.instance.llamado_id) | (mesas & Q(materia_id=self.instance.llamado.materia_id))
        self.fields['llamado'].queryset = MesaFinal.objects.filter(mesas).select_related('materia') \
            .order_by('materia__nombre_materia', 'llamado')
        self.fields['llamado'].empty_label = "Seleccione una mesa final"
        # "Materia - dd/mm/aaaa HH:MM" en vez del __str__ crudo de MesaFinal.
        self.fields['llamado'].label_from_instance = (
            lambda mesa: f"{mesa.materia.nombre_materia} - {mesa.llamado.strftime('%d/%m/%Y %H:%M')}"
        )

    def clean(self):
        cleaned_data = super().clean()
        usuario = cleaned_data.get('usuario')
        llamado = cleaned_data.get('llamado')

        if usuario and llamado:
            if usuario.rol != 'Estudiante':
                raise forms.ValidationError("Solo los estudiantes pueden inscribirse a mesas finales.")

            # Misma regla que usa el alumno al inscribirse solo (ver
            # inscripcionFinalEst): correlativas, cursada aprobada, final no
            # aprobado todavía, y el tope de MAX_OPORTUNIDADES_FINAL. Esta
            # vista es la que un Preceptor/Directivo usa para inscribir a un
            # alumno a mano, así que tiene que pasar por la misma validación
            # (antes este form no chequeaba nada de esto).
            puede, motivo = correlativas.puede_rendir(usuario.id, llamado.materia_id)
            if not puede:
                raise forms.ValidationError(motivo or "El estudiante no cumple los requisitos para rendir este final.")

        return cleaned_data


class InscripcionMateriaForm(forms.ModelForm):
    # CORREGIDO: Filtrar SOLO usuarios con rol 'Estudiante' (no superuser)
    usuario = forms.ModelChoiceField(
        queryset=Usuario.objects.filter(rol='Estudiante', is_superuser=False, is_active=True).order_by('nombre_completo'),
        empty_label="Seleccione un estudiante",
        widget=forms.Select(attrs={'class': 'form-control'}),
        label='Estudiante'
    )
    
    # Filtrar solo materias que tengan inscripción abierta
    materia = forms.ModelChoiceField(
        queryset=Materia.objects.de_alta().filter(inscripcionAbierta=True).order_by('nombre_materia'),
        empty_label="Seleccione una materia",
        widget=forms.Select(attrs={'class': 'form-control'}),
        label='Materia'
    )
    
    # Usar las opciones correctas de modalidad
    modalidad = forms.ChoiceField(
        choices=[('', 'Seleccione modalidad')] + list(MODALIDAD_CHOICES),
        widget=forms.Select(attrs={'class': 'form-control'}),
        label='Modalidad',
        required=False
    )
    
    # Campo institución como input manual - SOLO REQUERIDO para Itinerante
    institucion = forms.CharField(
        max_length=100,
        required=False,
        widget=forms.TextInput(attrs={
            'class': 'form-control', 
            'placeholder': 'Ingrese la institución (Solo en modalidad Itinerante)'
        }),
        label='Institución (Solo en modalidad Itinerante)'
    )
    
    # Campo turno con opciones predefinidas - SOLO REQUERIDO para Itinerante
    turno = forms.ChoiceField(
        choices=[('', 'Seleccione turno (Solo en modalidad Itinerante)')] + [('Mañana','Mañana'), ('Tarde','Tarde'), ('Noche','Noche')],
        widget=forms.Select(attrs={'class': 'form-control'}),
        label='Turno (Solo en modalidad Itinerante)',
        required=False
    )
    
    class Meta:
        model = usuarios_materia
        fields = ['usuario', 'materia', 'modalidad', 'institucion', 'turno']
        labels = {
            'usuario': 'Estudiante',
            'materia': 'Materia',
            'modalidad': 'Modalidad',
            'institucion': 'Institución (Solo en modalidad Itinerante)',
            'turno': 'Turno (Solo en modalidad Itinerante)'
        }
    
    def clean(self):
        cleaned_data = super().clean()
        modalidad = cleaned_data.get('modalidad')
        institucion = cleaned_data.get('institucion')
        turno = cleaned_data.get('turno')
        
        # Validar que si la modalidad es "Itinerante", institución y turno sean requeridos
        if modalidad == 'Itinerante':
            if not institucion:
                self.add_error('institucion', 'Este campo es requerido para la modalidad Itinerante.')
            if not turno:
                self.add_error('turno', 'Este campo es requerido para la modalidad Itinerante.')
        
        return cleaned_data

class NotaFinalForm(forms.Form):
    """Carga del resultado de un llamado a final: lo que el preceptor transcribe
    del acta en papel. O hay nota, o el alumno estuvo ausente; no ambas cosas."""
    nota_final = forms.DecimalField(max_digits=4, decimal_places=2, min_value=0, max_value=10, required=False)
    ausente = forms.BooleanField(required=False)
    numero_acta = forms.CharField(max_length=50, required=False)
    folio = forms.CharField(max_length=50, required=False)
    # Issue #204: solo se pide (y solo es obligatorio) cuando ya había un
    # resultado cargado antes, es decir que esta carga es una corrección de
    # un error de tipeo. Ver cargar_nota_final.
    motivo_correccion = forms.CharField(max_length=255, required=False, widget=forms.Textarea(attrs={'rows': 2}))

    def __init__(self, *args, es_correccion=False, fecha_llamado=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.es_correccion = es_correccion
        self.fecha_llamado = fecha_llamado
        if es_correccion:
            self.fields['motivo_correccion'].required = True

    def clean(self):
        cleaned_data = super().clean()
        # #308: el resultado sale del acta que firma el tribunal, así que no
        # puede existir antes del examen. Evita cargar una nota en la mesa
        # equivocada (una futura) y que el estudiante la vea como aprobada.
        if self.fecha_llamado and self.fecha_llamado > timezone.now():
            fecha = timezone.localtime(self.fecha_llamado).strftime('%d/%m/%Y %H:%M')
            raise forms.ValidationError(
                f'Esta mesa todavía no se tomó (es el {fecha}). El resultado se carga '
                'después del examen, con el acta firmada.'
            )
        nota_final = cleaned_data.get('nota_final')
        ausente = cleaned_data.get('ausente')
        if ausente and nota_final is not None:
            raise forms.ValidationError('Un alumno ausente no puede tener nota: elegí una de las dos opciones.')
        if not ausente and nota_final is None:
            raise forms.ValidationError('Ingresá una nota o marcá al alumno como ausente.')
        return cleaned_data

class NotaCursadaForm(forms.ModelForm):
    class Meta:
        model = usuarios_materia
        fields = ('nota_cursada', 'nota_final')
        widgets = {
            'nota_cursada': forms.NumberInput(attrs={'min': '0', 'max': '10'}),
            'nota_final': forms.NumberInput(attrs={'min': '0', 'max': '10'}),
        }

    def clean_nota_cursada(self):
        nota = self.cleaned_data.get('nota_cursada')
        if nota is not None:
            if nota < 0 or nota > 10:
                raise forms.ValidationError("La nota debe estar entre 0 y 10.")
        return nota

    def clean_nota_final(self):
        nota = self.cleaned_data.get('nota_final')
        if nota is not None:
            if nota < 0 or nota > 10:
                raise forms.ValidationError("La nota debe estar entre 0 y 10.")
        return nota

    def clean(self):
        cleaned_data = super().clean()
        nota_cursada = cleaned_data.get('nota_cursada')
        nota_final = cleaned_data.get('nota_final')

        if self.instance and hasattr(self.instance, 'modalidad'):
            modalidad = self.instance.modalidad
            if modalidad in ('Regular', 'Itinerante'):
                nota_cursada_final = nota_cursada if nota_cursada is not None else getattr(self.instance, 'nota_cursada', None)
                if nota_final is not None and nota_cursada_final is None:
                    raise forms.ValidationError(
                        f'Para la modalidad "{modalidad}" debe cargar primero la nota de cursada antes de la nota final.'
                    )

        return cleaned_data
    
    

class FiltroInscripcionForm(forms.Form):
    estudiante = forms.CharField(required=False)
    materia = forms.CharField(required=False)

# En forms.py
class ArchivoForm(forms.Form):
    csv_file = forms.FileField(
        label='Seleccione un archivo csv', 
        required=True,
        widget=forms.FileInput(attrs={
            'class': 'form-control',
            'accept': '.csv'
        })
    )
    # Las filas sin columna Rol se crean con este rol. Así la planilla de
    # docentes de la institución, que no trae Rol, se carga eligiendo
    # Profesor, en vez de crearlos como estudiantes sin aviso (#285).
    rol_por_defecto = forms.ChoiceField(
        label='Si una fila no trae la columna Rol, crear el usuario como',
        choices=Usuario.ROL_CHOICES, initial=Usuario.ESTUDIANTE, required=False,
    )

    def __init__(self, *args, roles_permitidos=None, **kwargs):
        super().__init__(*args, **kwargs)
        if roles_permitidos is not None:
            self.fields['rol_por_defecto'].choices = _roles(roles_permitidos)
    
    def clean_csv_file(self):
        file = self.cleaned_data['csv_file']
        
        # Validar tamaño del archivo (5MB máximo)
        if file.size > 5 * 1024 * 1024:
            raise forms.ValidationError('El archivo no puede ser mayor a 5MB.')
        
        # Validar extensión
        if not file.name.endswith('.csv'):
            raise forms.ValidationError('Solo se permiten archivos CSV.')
        
        return file

class ElegirPasswordForm(SetPasswordForm):
    """Contraseña nueva desde el link del correo (#302).

    La traducción de Django dice "no coinciden entre si" (sin tilde y de
    usted); el sistema habla de vos.
    """
    error_messages = {
        **SetPasswordForm.error_messages,
        'password_mismatch': 'Las dos contraseñas no coinciden.',
    }
